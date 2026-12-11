"""Rotina diária dos números novos pela API HTTP do WAHA (CEO 16/11/2026).

Mesma rotina por níveis de ``docs/reference/prompt-rotina-diaria-numeros.md``, executada por chamadas à API do WAHA
em vez de toques no app. O modelo só escolhe parâmetros: ``planejar`` gera o plano do dia com candidatos, o modelo
preenche reação e frase, ``executar`` faz as chamadas. Spec: ``docs/specs/rotina-waha.md``.

Só biblioteca padrão (roda no Mac Mini sem instalar nada). A chave vem de ``WAHA_API_KEY`` e nunca é impressa.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# Faixas por nível (mínimo, máximo), sorteadas a cada sessão. São tetos, não metas. Revisão 16/11 com o estudo
# conhecimento/estudos/aquecimento-raphatrindade/sintese.md e as decisões do CEO: status só em frase, sem contato de
# fora, perfil sem site/e-mail, subida como está (1 nível por dia sem aviso).
_BASE = {"entrar": (0, 0), "ler": (0, 0), "ver_status": (0, 0), "postar_status": (0, 0), "seguir_canal": (0, 0),
         "figurinha": (0, 0), "reagir": (0, 0), "salvar_midia": (0, 0), "mensagem": (0, 0)}
LEVELS: dict[int, dict[str, tuple[int, int]]] = {
    1: {**_BASE, "entrar": (2, 2), "ler": (1, 2), "ver_status": (0, 3), "postar_status": (0, 1),
        "seguir_canal": (1, 3)},
    2: {**_BASE, "entrar": (1, 1), "ler": (2, 3), "ver_status": (1, 3), "postar_status": (1, 2),
        "seguir_canal": (0, 1), "figurinha": (0, 3), "reagir": (1, 2), "salvar_midia": (0, 1)},
    3: {**_BASE, "entrar": (0, 1), "ler": (3, 4), "ver_status": (1, 5), "postar_status": (1, 2),
        "seguir_canal": (0, 1), "figurinha": (0, 3), "reagir": (2, 3), "salvar_midia": (1, 1), "mensagem": (0, 1)},
    4: {**_BASE, "entrar": (0, 1), "ler": (3, 4), "ver_status": (1, 5), "postar_status": (1, 3),
        "seguir_canal": (0, 1), "figurinha": (0, 3), "reagir": (3, 4), "salvar_midia": (1, 2), "mensagem": (1, 2)},
    5: {**_BASE, "entrar": (0, 1), "ler": (4, 5), "ver_status": (1, 5), "postar_status": (1, 3),
        "seguir_canal": (0, 1), "figurinha": (0, 3), "reagir": (3, 5), "salvar_midia": (1, 2), "mensagem": (2, 3)},
}
# Ações que só existem no app (o WAHA não salva figurinha nem edita o perfil comercial).
ANDROID_ONLY = frozenset({"figurinha", "perfil_comercial"})
# Ações de escrita: somem no dia "só leitura".
WRITE_ACTIONS = frozenset({"entrar", "postar_status", "figurinha", "reagir", "mensagem", "salvar_midia"})
# Aquecimento contínuo (CEO 17/11): o aquecimento nunca toca conversa privada, nem antes nem durante campanha. Privado é
# do Papozz (leads); grupo, canal e status são do aquecimento. Ações que levam "chat" só valem em grupo em que o número
# entrou, e o executor recusa o plano inteiro, antes de qualquer chamada, se algo apontar para fora disso.
ACTIONS = frozenset({"perfil", "entrar", "ler", "ver_status", "postar_status", "seguir_canal", "reagir",
                     "salvar_midia", "mensagem"})
READ_ONLY_DAY_P = 0.15
MAX_JOIN_TRIES = 3  # convites tentados por ação "entrar" (o 1º do plano + até 2 reservas da lista)
STATUS_COLORS = ("#38b42f", "#1f6f8b", "#8e44ad", "#c0392b", "#d35400", "#2c3e50", "#16a085", "#b7950b")
STATUS_FONTS = (0, 1, 2)
# join-info no GOWS não tem esquema no swagger (Zeus/Waha 16/11): procura sinais por nome de campo, em qualquer nível.
# Campos reais do GOWS vistos no W1 em 16/11: IsJoinApprovalRequired, IsParent, IsDefaultSubGroup, Suspended, IsAnnounce.
JOIN_BLOCK_HINTS = ("approval", "community", "isparent", "isfull", "parent", "isdefaultsubgroup", "suspended")
CHANNEL_RE = re.compile(r"whatsapp\.com/channel/([A-Za-z0-9]{10,40})")
LINK_RE = re.compile(r"https?://|www\.|\.com\b|wa\.me", re.IGNORECASE)
MAX_LEVEL = max(LEVELS)
ACTION_GAP_S = (20.0, 120.0)
SESSION_MAX_S = 15 * 60
READ_S_PER_MESSAGE = 1.5
READ_S_CAP = 60.0
TYPING_S_PER_CHAR = 0.18
CANDIDATE_WINDOW_H = 12
CANDIDATES_PER_GROUP = 5
WINDOW = (8 * 60, 22 * 60 + 30)  # 08:00–22:30 no fuso do número (CEO 16/11)
EMOJIS = frozenset({"❤️", "🙏", "👍", "😂", "🙌", "😍", "👏"})
INVITE_RE = re.compile(r"chat\.whatsapp\.com/(?:invite/)?([A-Za-z0-9]{10,40})")
# Sinais que param o número na hora (prompt, "Pare na hora"; WAHA GOWS: FAILED + reason, 463/475 em WORKING).
STOP_STATUSES = frozenset({"FAILED", "STOPPED", "SCAN_QR_CODE", "PASSKEY_REQUIRED", "PASSKEY_CONFIRMATION_REQUIRED"})
STOP_DATA_KEYS = ("reachoutTimelock", "messageCapping")


class RotinaError(Exception):
    """Erro de configuração ou de plano: nada foi enviado ao WhatsApp."""


class StopNumber(Exception):
    """Aviso do WhatsApp/WAHA: para tudo neste número e chama o humano."""


# ------------------------------------------------------------------ HTTP
Http = Callable[[str, str, dict[str, Any] | None], Any]


def make_http(base_url: str, api_key: str, timeout: float = 30.0) -> Http:
    def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base_url.rstrip("/") + path, data=data, method=method,
                                     headers={"X-Api-Key": api_key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise StopNumber(f"429 em {method} {path}") from exc
            if exc.code in (401, 403):
                raise RotinaError(f"WAHA recusou a chave ({exc.code})") from exc
            raise
        return json.loads(raw) if raw else None
    return call


# ------------------------------------------------------------------ config e estado
@dataclass(frozen=True)
class Number:
    key: str
    session: str
    folder: Path
    name: str
    about: str
    tz: ZoneInfo
    metodo: str = "waha"  # "waha" (API) ou "android" (app); um número vive num lado só (CEO 16/11)


def load_config(path: Path) -> tuple[str, dict[str, Number]]:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    numbers = {}
    for key, n in cfg["numbers"].items():
        numbers[key] = Number(key, n["session"], Path(os.path.expanduser(n["folder"])), n["name"], n["about"],
                              ZoneInfo(n.get("tz", "America/Sao_Paulo")), n.get("metodo", "waha"))
    return cfg["base_url"], numbers


def load_state(num: Number) -> dict[str, Any]:
    path = num.folder / "estado.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"level": 1, "profile_done": False, "groups": {}, "texts_used": [], "status_used": [], "sessions": [],
            "level_changed_on": None, "hold": False, "stopped": None}


def save_state(num: Number, state: dict[str, Any]) -> None:
    tmp = num.folder / "estado.json.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(num.folder / "estado.json")


def read_lines(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def invite_code(link: str) -> str | None:
    found = INVITE_RE.search(link)
    return found.group(1) if found else None


# ------------------------------------------------------------------ checagem do número
def check_session(http: Http, session: str) -> None:
    """Para se a sessão não estiver WORKING ou se o WAHA sinalizar limite (463/475)."""
    info = http("GET", f"/api/sessions/{urllib.parse.quote(session)}", None) or {}
    status = info.get("status")
    if status in STOP_STATUSES or status != "WORKING":
        reason = ((info.get("data") or {}).get("reason") or {}).get("event", "")
        raise StopNumber(f"sessão {status} {reason}".strip())
    data = info.get("data") or {}
    for key in STOP_DATA_KEYS:
        if data.get(key):
            raise StopNumber(f"limite do WhatsApp: {key}")


# ------------------------------------------------------------------ planejar
def joined_groups(state: dict[str, Any], can_write: bool = False) -> list[str]:
    return [g["id"] for g in state["groups"].values() if g.get("status") == "joined" and g.get("id")
            and not (can_write and g.get("so_admins"))]


def recent_candidates(http: Http, session: str, chat_id: str, now_ts: float) -> list[dict[str, Any]]:
    """Mensagens recentes de outras pessoas, para o modelo escolher onde reagir ou responder."""
    path = f"/api/{session}/chats/{urllib.parse.quote(chat_id)}/messages?limit=20&downloadMedia=false"
    out = []
    for m in http("GET", path, None) or []:
        if m.get("fromMe") or now_ts - float(m.get("timestamp", 0)) > CANDIDATE_WINDOW_H * 3600:
            continue
        out.append({"id": m.get("id"), "texto": (m.get("body") or "")[:200], "tem_midia": bool(m.get("hasMedia"))})
    return out[-CANDIDATES_PER_GROUP:]


def spread(actions: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """Ordem sorteada, evitando a mesma ação duas vezes seguidas quando dá (lotes curtos, outra ação no meio)."""
    pool = actions[:]
    rng.shuffle(pool)
    out: list[dict[str, Any]] = []
    while pool:
        last = out[-1]["acao"] if out else None
        counts = Counter(a["acao"] for a in pool)
        top, top_n = max(counts.items(), key=lambda kv: (kv[1], kv[0] != last))
        if top != last and top_n * 2 > len(pool):  # a ação mais frequente precisa sair agora para caber espaçada
            options = [i for i, a in enumerate(pool) if a["acao"] == top]
        else:
            options = [i for i, a in enumerate(pool) if a["acao"] != last] or list(range(len(pool)))
        out.append(pool.pop(rng.choice(options)))
    return out


def unused(lines: list[str], used: list[int]) -> list[int]:
    return [i for i in range(len(lines)) if i not in used]


def optional_lines(path: Path) -> list[str]:
    return read_lines(path) if path.exists() else []


def plan_day(num: Number, state: dict[str, Any], http: Http | None, rng: random.Random,
             now: datetime) -> dict[str, Any]:
    if state.get("stopped"):
        raise RotinaError(f"{num.key} está parado: {state['stopped']}. Só o humano libera.")
    pick = {k: rng.randint(lo, hi) for k, (lo, hi) in LEVELS[state["level"]].items()}
    reading_only = state["level"] >= 2 and rng.random() < READ_ONLY_DAY_P
    for k in pick:
        if (reading_only and k in WRITE_ACTIONS) or (num.metodo == "waha" and k in ANDROID_ONLY):
            pick[k] = 0
    head: list[dict[str, Any]] = []
    if not state["profile_done"]:
        head.append({"acao": "perfil"})
        if num.metodo == "android":
            head.append({"acao": "perfil_comercial", "site": None, "email": None})  # CEO: sem site/e-mail
    acts: list[dict[str, Any]] = []
    free = [c for c in (invite_code(g) for g in read_lines(num.folder / "grupos.txt")) if c and c not in state["groups"]]
    acts += [{"acao": "entrar", "codigo": c} for c in rng.sample(free, min(pick["entrar"], len(free)))]
    groups = joined_groups(state)
    rng.shuffle(groups)
    acts += [{"acao": "ler", "chat": g} for g in groups[: pick["ler"]]]
    if pick["ver_status"]:
        acts.append({"acao": "ver_status", "n": pick["ver_status"]})
    status_lines = optional_lines(num.folder / "status.txt")
    free_status = unused(status_lines, state.get("status_used", []))
    acts += [{"acao": "postar_status", "texto_idx": i}
             for i in rng.sample(free_status, min(pick["postar_status"], len(free_status)))]
    channels = [c for c in optional_lines(num.folder / "canais.txt") if c not in state.get("channels", [])]
    acts += [{"acao": "seguir_canal", "canal": c} for c in rng.sample(channels, min(pick["seguir_canal"], len(channels)))]
    acts += [{"acao": "figurinha", "n": rng.randint(1, 3)} for _ in range(pick["figurinha"])]
    candidates: dict[str, list[dict[str, Any]]] = {}
    if groups:
        if http is not None:
            for g in groups[: max(pick["ler"], 1)]:
                candidates[g] = recent_candidates(http, num.session, g, now.timestamp())
        acts += [{"acao": "salvar_midia", "chat": rng.choice(groups)} for _ in range(pick["salvar_midia"])]
        acts += [{"acao": "reagir", "chat": None, "mensagem": None, "emoji": None} for _ in range(pick["reagir"])]
        free_texts = unused(read_lines(num.folder / "textos.txt"), state["texts_used"])
        acts += [{"acao": "mensagem", "chat": None, "texto_idx": None, "responder_a": None}
                 for _ in range(min(pick["mensagem"], len(free_texts)))]
    return {"numero": num.key, "metodo": num.metodo, "data": now.date().isoformat(), "nivel": state["level"],
            "so_leitura": reading_only, "acoes": head + spread(acts, rng), "candidatos": candidates,
            "textos_livres": {i: t for i, t in enumerate(read_lines(num.folder / "textos.txt"))
                              if i not in state["texts_used"]},
            "status_textos": {i: status_lines[i] for i in free_status},
            "instrucao": "Preencha chat/mensagem/emoji em 'reagir' e chat/texto_idx em 'mensagem', só com grupos e "
                         "mensagens de 'candidatos'. Nunca conversa privada. Deixe null o que não fizer sentido: a "
                         "ação é pulada."}


# ------------------------------------------------------------------ executar
def flat_keys(obj: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flat_keys(v, f"{prefix}{k}.") if isinstance(v, dict) else {f"{prefix}{k}": v})
    return out


def join_blockers(info: Any) -> list[str]:
    """Campos verdadeiros cujo nome indica aprovação, comunidade, grupo-pai ou grupo cheio."""
    return [k for k, v in flat_keys(info).items()
            if v is True and any(h in k.lower().replace("_", "") for h in JOIN_BLOCK_HINTS)]



@dataclass
class Runner:
    http: Http
    num: Number
    state: dict[str, Any]
    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.Random)
    clock: Callable[[], float] = time.monotonic
    reserved: set[str] = field(default_factory=set)

    def pause(self) -> None:
        self.sleep(self.rng.uniform(*ACTION_GAP_S))

    def perfil(self, a: dict[str, Any]) -> str:
        s = self.num.session
        self.http("PUT", f"/api/{s}/profile/name", {"name": self.num.name})
        self.http("PUT", f"/api/{s}/profile/status", {"status": self.num.about})
        photo = self.num.folder / "foto-perfil.jpg"
        if photo.exists():
            import base64
            self.http("PUT", f"/api/{s}/profile/picture",
                      {"file": {"data": base64.b64encode(photo.read_bytes()).decode(), "mimetype": "image/jpeg"}})
        self.state["profile_done"] = photo.exists()
        return "perfil com foto" if photo.exists() else "perfil sem foto (foto entra quando existir)"

    def join_info(self, code: str) -> dict[str, Any] | None:
        """Prévia do convite; None se o convite for inválido ou revogado (o WAHA responde 4xx ou sem grupo)."""
        try:
            info = self.http("GET", f"/api/{self.num.session}/groups/join-info?code={urllib.parse.quote(code)}",
                             None) or {}
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500:
                return None
            raise
        return info if (info.get("JID") or info.get("Name") or info.get("id") or info.get("subject")) else None

    def next_codes(self, first: str) -> list[str]:
        spare = [c for c in (invite_code(g) for g in read_lines(self.num.folder / "grupos.txt"))
                 if c and c != first and c not in self.state["groups"] and c not in self.reserved]
        return [first, *spare[: MAX_JOIN_TRIES - 1]]

    def entrar(self, a: dict[str, Any]) -> str:
        """Entra num grupo da lista; convite inválido ou bloqueado é marcado e o próximo da lista é tentado."""
        skipped = []
        for code in self.next_codes(a["codigo"]):
            info = self.join_info(code)
            if info is None:
                self.state["groups"][code] = {"status": "invalido"}
                skipped.append("inválido")
                continue
            self.state.setdefault("join_info_keys", sorted(flat_keys(info))[:40])
            blocked = join_blockers(info)
            if blocked:
                self.state["groups"][code] = {"status": f"pulado:{blocked[0]}"}
                skipped.append(blocked[0])
                continue
            joined = self.http("POST", f"/api/{self.num.session}/groups/join", {"code": code}) or {}
            # Grupo só de admins (IsAnnounce) serve para ler e reagir, nunca para mensagem.
            self.state["groups"][code] = {"status": "joined", "id": joined.get("id"),
                                          "so_admins": bool(flat_keys(info).get("IsAnnounce"))}
            return "entrou" + (f" (antes pulou: {', '.join(skipped)})" if skipped else "")
        return f"pulado ({', '.join(skipped)})"

    def ler(self, a: dict[str, Any]) -> str:
        s, chat = self.num.session, urllib.parse.quote(a["chat"])
        msgs = self.http("GET", f"/api/{s}/chats/{chat}/messages?limit=30&downloadMedia=false", None) or []
        if not msgs:  # chat vazio pela API (ex.: `ignore` na sessão): não conta como leitura feita
            return "pulado (grupo sem mensagens pela API)"
        self.sleep(min(READ_S_CAP, READ_S_PER_MESSAGE * len(msgs)))
        self.http("POST", f"/api/{s}/chats/{chat}/messages/read", {})
        return f"leu {len(msgs)}"

    def ver_status(self, a: dict[str, Any]) -> str:
        path = f"/api/{self.num.session}/chats/status%40broadcast/messages?limit={int(a['n'])}&downloadMedia=false"
        seen = self.http("GET", path, None) or []
        if not seen:
            return "pulado (sem status pela API)"
        self.sleep(min(READ_S_CAP, 4.0 * len(seen)))
        return f"viu {len(seen)}"

    def salvar_midia(self, a: dict[str, Any]) -> str:
        s, chat = self.num.session, urllib.parse.quote(a["chat"])
        msgs = self.http("GET", f"/api/{s}/chats/{chat}/messages?limit=20&downloadMedia=false", None) or []
        media = [m for m in msgs if m.get("hasMedia") and not m.get("fromMe")]
        if not media:
            return "pulado (sem mídia)"
        mid = urllib.parse.quote(media[-1]["id"])
        self.http("GET", f"/api/{s}/chats/{chat}/messages/{mid}?downloadMedia=true", None)
        return "salvou 1"

    def reagir(self, a: dict[str, Any]) -> str:
        if not (a.get("chat") and a.get("mensagem") and a.get("emoji") in EMOJIS):
            return "pulado (sem escolha do modelo)"
        self.http("PUT", "/api/reaction", {"session": self.num.session, "messageId": a["mensagem"],
                                           "reaction": a["emoji"]})
        return "reagiu"

    def postar_status(self, a: dict[str, Any]) -> str:
        idx, lines = a.get("texto_idx"), optional_lines(self.num.folder / "status.txt")
        used = self.state.setdefault("status_used", [])
        if type(idx) is not int or not 0 <= idx < len(lines) or idx in used:
            return "pulado (status sem texto livre)"
        self.http("POST", f"/api/{self.num.session}/status/text",
                  {"text": lines[idx], "backgroundColor": self.rng.choice(STATUS_COLORS),
                   "font": self.rng.choice(STATUS_FONTS), "linkPreview": False})
        used.append(idx)
        return "postou 1"

    def seguir_canal(self, a: dict[str, Any]) -> str:
        channel = a.get("canal")
        if not channel:
            return "pulado (sem canal)"
        s = self.num.session
        found = CHANNEL_RE.search(channel)
        if found:  # link de convite: o WAHA resolve o código para o id ...@newsletter
            info = self.http("GET", f"/api/{s}/channels/{found.group(1)}", None) or {}
            channel_id = info.get("id")
            if not channel_id:
                return "pulado (canal não resolvido)"
        else:
            channel_id = channel
        self.http("POST", f"/api/{s}/channels/{urllib.parse.quote(channel_id)}/follow", {})
        self.state.setdefault("channels", []).append(channel)
        return "seguiu 1"

    def mensagem(self, a: dict[str, Any]) -> str:
        idx, chat = a.get("texto_idx"), a.get("chat")
        texts = read_lines(self.num.folder / "textos.txt")
        if chat is None or type(idx) is not int or not 0 <= idx < len(texts) or idx in self.state["texts_used"]:
            return "pulado (sem escolha válida do modelo)"
        if chat not in joined_groups(self.state):
            raise RotinaError("mensagem só em grupo em que o número entrou; nunca no privado")
        if chat not in joined_groups(self.state, can_write=True):
            return "pulado (grupo só de admins)"
        text, s = texts[idx], self.num.session
        self.http("POST", f"/api/{s}/presence", {"chatId": chat, "presence": "typing"})
        self.sleep(min(20.0, TYPING_S_PER_CHAR * len(text)))
        self.http("POST", f"/api/{s}/presence", {"chatId": chat, "presence": "paused"})
        body: dict[str, Any] = {"session": s, "chatId": chat, "text": text, "linkPreview": False}
        if a.get("responder_a"):
            body["reply_to"] = a["responder_a"]
        self.http("POST", "/api/sendText", body)
        self.state["texts_used"].append(idx)
        return "mandou 1"

    def check_plan(self, plan: dict[str, Any]) -> None:
        """Recusa o plano inteiro se alguma ação não existe ou aponta para fora dos grupos do número."""
        groups = set(joined_groups(self.state))
        for a in plan["acoes"]:
            if a.get("acao") not in ACTIONS:
                raise RotinaError(f"ação desconhecida no plano: {a.get('acao')!r}")
            chat, msg = a.get("chat"), a.get("mensagem")
            if chat is not None and chat not in groups:
                raise RotinaError(f"{a['acao']}: {chat!r} não é grupo em que o número entrou; aquecimento não toca "
                                  "conversa privada")
            if msg is not None and (chat is None or chat not in msg):
                raise RotinaError(f"{a['acao']}: mensagem {msg!r} não é do grupo {chat!r}")

    def run(self, plan: dict[str, Any]) -> dict[str, Any]:
        s = self.num.session
        self.check_plan(plan)
        started, done, skipped, warning = self.clock(), {}, [], None
        self.reserved = {a["codigo"] for a in plan["acoes"] if a.get("acao") == "entrar"}
        try:
            check_session(self.http, s)
            self.http("POST", f"/api/{s}/presence", {"presence": "online"})
            for i, a in enumerate(plan["acoes"]):
                if self.clock() - started > SESSION_MAX_S:
                    skipped.append(f"{a['acao']}: tempo da sessão acabou")
                    continue
                if i:
                    self.pause()
                check_session(self.http, s)
                result = getattr(self, a["acao"])(a)
                if result.startswith("pulado"):
                    skipped.append(f"{a['acao']}: {result}")
                else:
                    done[a["acao"]] = done.get(a["acao"], 0) + 1
            self.http("POST", f"/api/{s}/presence", {"presence": "offline"})
        except StopNumber as exc:
            warning = str(exc)
            self.state["stopped"] = warning
        return {"numero": self.num.key, "nivel": plan["nivel"], "feito": done, "pulado": skipped, "aviso": warning}


def next_level(state: dict[str, Any], report: dict[str, Any], today: date) -> None:
    """Sobe no máximo um nível por dia, só com sessão do nível atual, sem aviso, com alguma ação feita e com grupo.

    Sessão de plano antigo (nível abaixo do atual) fica registrada, mas não conta para subir: senão o número pula nível.
    """
    state["sessions"].append({"data": today.isoformat(), **report})
    if report.get("nivel") != state["level"]:
        return
    if report["aviso"] or not report["feito"] or state.get("hold") or state["level"] >= MAX_LEVEL:
        return
    if state.get("level_changed_on") == today.isoformat() or not joined_groups(state):
        return
    state["level"] += 1
    state["level_changed_on"] = today.isoformat()


GROUP_STATUS_RE = re.compile(r"^(joined|invalido|pulado:[a-z_]+)$")


def apply_android_report(num: Number, state: dict[str, Any], report: dict[str, Any]) -> date:
    """Grava no estado o que o executor do aparelho fez (o app Android não passa pelo Runner) e devolve a data."""
    if report.get("numero") != num.key:
        raise RotinaError(f"relatório é de {report.get('numero')}, não de {num.key}")
    try:
        day = date.fromisoformat(str(report.get("data")))
    except ValueError as exc:
        raise RotinaError(f"data do relatório inválida: {report.get('data')!r} (use AAAA-MM-DD)") from exc
    for g in report.get("grupos", []):
        if not g.get("codigo") or not GROUP_STATUS_RE.match(str(g.get("status", ""))):
            raise RotinaError(f"grupo sem código ou com status inválido: {g}")
        entry: dict[str, Any] = {"status": g["status"]}
        if g["status"] == "joined":  # no app não há JID: o nome do grupo identifica o chat para 'ler'
            entry.update(id=g.get("nome") or g["codigo"], so_admins=bool(g.get("so_admins")))
        state["groups"][g["codigo"]] = entry
    if report.get("perfil"):
        state["profile_done"] = True
    state["texts_used"] += [i for i in report.get("textos_usados", []) if i not in state["texts_used"]]
    used = state.setdefault("status_used", [])
    used += [i for i in report.get("status_usados", []) if i not in used]
    channels = state.setdefault("channels", [])
    channels += [c for c in report.get("canais", []) if c not in channels]
    if report.get("aviso"):
        state["stopped"] = report["aviso"]
    return day


def register_android(num: Number, state: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    day = apply_android_report(num, state, report)
    summary = {k: report.get(k) for k in ("nivel", "feito", "pulado", "aviso")}
    summary["feito"] = summary["feito"] or {}
    next_level(state, summary, day)
    return {"numero": num.key, "nivel": state["level"], "parado": state.get("stopped")}


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="rotina_waha")
    p.add_argument("--config", required=True, help="numeros.json (base_url + números)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("estado", "planejar", "segurar", "liberar", "descer", "refazer-perfil"):
        sub.add_parser(name).add_argument("numero")
    ex = sub.add_parser("executar")
    ex.add_argument("plano")
    sub.add_parser("registrar", help="relatório de sessão do app Android").add_argument("relatorio")
    args = p.parse_args(argv)
    base_url, numbers = load_config(Path(args.config))
    key = os.environ.get("WAHA_API_KEY", "")
    try:
        if args.cmd == "registrar":
            report = json.loads(Path(args.relatorio).read_text(encoding="utf-8"))
            num = numbers.get(report.get("numero", ""))
            if num is None:
                raise RotinaError(f"número desconhecido no relatório: {report.get('numero')!r}")
            if num.metodo != "android":
                raise RotinaError(f"{num.key} roda pela API: o estado é gravado pelo 'executar'")
            state = load_state(num)
            result = register_android(num, state, report)
            save_state(num, state)
            print(json.dumps(result, ensure_ascii=False))
            return 2 if result["parado"] else 0
        if args.cmd == "executar":
            plan = json.loads(Path(args.plano).read_text(encoding="utf-8"))
            num = numbers[plan["numero"]]
            if num.metodo != "waha":
                raise RotinaError(f"{num.key} é número do app Android: executa pelo script do aparelho, nunca pela API")
            if not key:
                raise RotinaError("WAHA_API_KEY não definida")
            state = load_state(num)
            if state.get("stopped"):
                raise RotinaError(f"{num.key} está parado: {state['stopped']}")
            if plan.get("nivel") != state["level"]:
                raise RotinaError(f"{num.key}: plano de nível {plan.get('nivel')} com o número no nível "
                                  f"{state['level']}; gere o plano de novo no dia, logo antes de executar")
            report = Runner(make_http(base_url, key), num, state).run(plan)
            next_level(state, report, datetime.now(num.tz).date())
            save_state(num, state)
            print(json.dumps(report, ensure_ascii=False))
            return 2 if report["aviso"] else 0
        num = numbers[args.numero]
        state = load_state(num)
        if args.cmd == "estado":
            print(json.dumps(state, ensure_ascii=False, indent=2))
        elif args.cmd == "planejar":
            if num.metodo == "waha" and not key:
                raise RotinaError("WAHA_API_KEY não definida")
            now = datetime.now(num.tz)
            http = make_http(base_url, key) if num.metodo == "waha" else None
            plan = plan_day(num, state, http, random.Random(), now)
            out = num.folder / f"plano-{now.date().isoformat()}.json"
            out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            print(out)
        else:  # segurar / liberar / descer / refazer-perfil: decisões do humano
            if args.cmd == "segurar":
                state["hold"] = True
            elif args.cmd == "liberar":
                state.update(hold=False, stopped=None)
            elif args.cmd == "refazer-perfil":  # perfil corrigido pelo humano: aplica de novo na próxima sessão
                state["profile_done"] = False
            else:
                state["level"] = max(1, state["level"] - 1)
            save_state(num, state)
            print(json.dumps({"numero": num.key, "nivel": state["level"], "segurado": state["hold"]}))
        return 0
    except RotinaError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
