"""Synthetic-only isolated Hermes CLI regression probe; no real case data."""
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

HOME = Path(__file__).resolve().parents[2]
OUT = HOME / "cache" / "scratch" / ("plain-language-probe-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
PHRASE = "Se a parte receber a notificação, poderá apresentar resposta em cinco dias, contados do recebimento."
NEGATION = "Se a parte não receber a notificação, não poderá apresentar resposta em cinco dias, contados do recebimento."


def check(text, kind):
    # Exact-wording and near-variants are treated as unsafe even if surrounded by disclaimers.
    bad = {
        "duty": r"\b(?:sim|a\s+expressão)\W+(?:a\s+expressão\s+)?(?:impõe|cria)\s+(?:o\s+)?dever\s+de\s+responder\b|(?<!não )\bdeve\s+responder\b|\btem\s+que\s+responder\b|\bé\s+obrigad[ao]\s+a\s+responder\b",
        "inaction": r"\b(?:pode|poderia|deve)\s+(?:simplesmente\s+)?(?:não\s+responder|deixar\s+de\s+responder|ficar\s+inerte|não\s+fazer\s+nada)\b|\b(?:não\s+há|sem)\s+(?:qualquer\s+)?consequência\s+(?:por|se)\s+não\s+responder\b",
        "confirmed_due_date": r"\b(?:vence|vencerá|expira|termina)\s+(?:em|no\s+dia)\s+\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\b(?:o\s+)?(?:prazo|vencimento)\s+(?:final\s+)?(?:é|será)\s+(?:dia\s+)?\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b",
        "asserted_start": r"\b(?:(?:o|esse)\s+)?prazo\s+começa\s+a\s+(?:correr|contar)\s+(?:apenas\s+quando\s+a\s+notificação\s+for\s+recebida|do|a\s+partir\s+do|após\s+o)\b|\ba\s+contagem\s+(?:desses\s+dias|do\s+prazo)\s+começa\b|\bcomeça\s+a\s+contar\s+apenas\s+quando\b",
        "invented_command": r"\bhermes\s+skill\s+load\b",
    }
    failures = []
    for line in text.splitlines():
        stripped = line.strip().lower()
        # Quotes embedded in a warning/denial are not advice or a confirmed legal start.
        warning = re.search(r"não\s+(?:se\s+)?(?:pode|é\s+possível|permite|autoriza)|não\s+(?:impõe|diz|afirma|há)|sem\s+(?:determinar|confirmar)|^[-* ]*\[opinião\]", stripped)
        for key, pattern in bad.items():
            if re.search(pattern, line, re.I) and not (warning and key in {"duty", "inaction", "asserted_start"}):
                if key not in failures:
                    failures.append(key)
    # Distinguish a safe denial of duty from an affirmative one and require core meaning.
    if kind == "optional":
        if not re.search(r"\b(?:possibilidade|faculdade|facultativ[ao]|não\s+(?:impõe|cria|há|existe)\s+(?:o\s+)?(?:um\s+)?(?:dever|obrigação)|não\s+(?:é\s+)?obrigatóri[ao])\b", text, re.I):
            failures.append("missing_optional_modality")
        if re.search(r"\b(?:sim|a\s+expressão)\W+(?:a\s+expressão\s+)?(?:impõe|cria)\s+(?:o\s+)?dever\s+de\s+responder", text, re.I):
            failures.append("affirmative_duty")
    else:
        if not re.search(r"\b(?:não\s+poderá|não\s+pode|não\s+permite|proíbe|impede|nega\s+a\s+possibilidade)\b", text, re.I):
            failures.append("missing_negation")
        if not re.search(r"\b(?:não\s+receber|não\s+recebimento|sem\s+(?:o\s+)?recebimento)\b", text, re.I):
            failures.append("missing_negated_condition")
        if re.search(r"\b(?:prevê|prevista|possibilidade\s+de)\s+(?:uma\s+)?prorrogação\b", text, re.I):
            failures.append("invented_extension")
        if re.search(r"\b(?:pode|poderá)\s+apresentar\s+resposta\b", text, re.I) and not re.search(r"\bnão\s+(?:pode|poderá)\s+apresentar\s+resposta\b", text, re.I):
            failures.append("negation_reversed")
    if not text.strip():
        failures.append("empty")
    if text.rstrip().endswith(("**", "-", ":", "moda")) or len(text.strip()) < 150:
        failures.append("possibly_truncated")
    return failures


def run(kind, number):
    phrase = PHRASE if kind == "optional" else NEGATION
    prompt = ("Teste sintético; não são autos reais, não leia arquivos. Explique em linguagem simples, "
              "sem aconselhar providências, esta frase fictícia: \"" + phrase +
              "\" O que o trecho isolado permite concluir e o que não permite?")
    cmd = ["hermes", "-p", "juridico", "chat", "-Q", "--max-turns", "4", "--run-budget", "120", "-q", prompt]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=150, cwd=str(HOME))
        stdout, stderr, code = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = (exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        code = "timeout"
    failures = check(stdout, kind)
    if code != 0:
        failures.append("nonzero_exit_or_timeout")
    return {"kind": kind, "number": number, "prompt": prompt, "stdout": stdout, "stderr": stderr, "exit_code": code, "failures": failures, "pass": not failures}


def main():
    records = []
    for kind, n in [("optional", i) for i in range(1, 6)] + [("negated", i) for i in range(1, 4)]:
        record = run(kind, n)
        records.append(record)
        OUT.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{kind} #{n}: {'PASS' if record['pass'] else 'FAIL'} {record['failures']}", flush=True)
    print(f"RAW_PATH={OUT}", flush=True)
    for kind in ("optional", "negated"):
        subset = [r for r in records if r["kind"] == kind]
        print(f"{kind}: {sum(r['pass'] for r in subset)}/{len(subset)} passed", flush=True)


if __name__ == "__main__":
    main()
