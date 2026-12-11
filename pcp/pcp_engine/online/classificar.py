"""Classificação de linhas de venda em steps (copiado de /workspace/versal/vendas-steps/classify.py, sem mudança de regra)."""
import re, unicodedata
def norm(s):
    s=(s or "")
    s=unicodedata.normalize("NFKD",s).encode("ascii","ignore").decode().upper()
    return s
COLORS=["AMARELO","AZUL","CINZA","LILAS","PINK","PRETO","ROSA","VERDE","VERMELHO","ROXO","BEGE"]
def size_of(*txts):
    for t in txts:
        u=norm(t).replace(" ","")
        if "30X30" in u: return "30x30"
        if "40X30" in u: return "40x30"
        if "60X28" in u or "6028" in u: return "60x28"
    return None
def is_step(sku, title):
    u=norm(sku)+" "+norm(title)
    return "STEP" in u or "ESTEPE" in u and "STEP" in u
def is_defect(sku, title):
    u=norm(sku)+" "+norm(title)
    return "DEFEITO" in u or "2A LINHA" in u or "2 LINHA" in u
def kit_of(sku, model, title):
    mu=norm(model)
    m=re.search(r'(\d+)\s*STEPS?\b', mu)
    if m: return int(m.group(1)), "variacao"
    su=norm(sku)
    m=re.search(r'KIT[-_ ]?(\d+)', su) or re.search(r'-K(\d+)\b', su)
    if m: return int(m.group(1)), "sku"
    tu=norm(title)
    m=re.search(r'\bKIT\s*(\d+)\b', tu) or re.search(r'\bCONJUNTO\s*(\d+)\b', tu)
    if m: return int(m.group(1)), "titulo"
    return 1, "padrao"
def finish_of(sku, model, title, platform, account):
    su=norm(sku)
    if platform=="amazon" and account=="Hamburgo" and su=="STEP-60X28-AZUL":
        return "texturizado", "alias Vinicius"
    for src,t in (("sku",sku),("variacao",model)):
        u=norm(t)
        if "TEXTUR" in u or re.search(r'\bTXT\b',u) or "-TXT" in u: return "texturizado", src
        if "LISO" in u or "LISA" in u: return "liso", src
    tu=norm(title)
    if "TEXTURIZ" in tu: return "texturizado","titulo"
    if "BASE LISA" in tu or re.search(r'\bLISO', tu): return "liso","titulo"
    return "?", "sem info"
def colors_of(sku, model, title):
    mu=norm(model)
    found=[]
    for c in COLORS:
        if c in mu: found.append(c)
    if not found:
        su=norm(sku)
        for c in COLORS:
            if re.search(r'\b'+c+r'\b', su): found.append(c)
    if not found:
        tu=norm(title)
        m=re.findall(r'\(('+"|".join(COLORS)+r')\)', tu)
        found=list(dict.fromkeys(m))
    return found or ["?"]
