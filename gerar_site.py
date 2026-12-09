"""BRFUTEBOL: gera o site com as análises (roda no GitHub Actions)."""
"""BRFUTEBOL - motor de análise (v0.1)
Calcula probabilidades de vitória, gols e escanteios com modelo de Poisson.
Só usa a biblioteca padrão do Python. Os dados reais virão de uma API de futebol.
"""
from dataclasses import dataclass
from math import exp, factorial


@dataclass
class Time:
    nome: str
    jogos: int               # amostra usada nas médias
    gols_pro: float          # média de gols marcados (em casa se mandante, fora se visitante)
    gols_contra: float       # média de gols sofridos
    esc_pro: float           # média de escanteios a favor
    esc_contra: float        # média de escanteios contra


@dataclass
class Liga:
    gols_casa: float         # média de gols do mandante na liga
    gols_fora: float         # média de gols do visitante na liga
    esc_por_time: float      # média de escanteios por time na liga


def poisson(k: int, lam: float) -> float:
    return exp(-lam) * lam ** k / factorial(k)


def prob_over(lam: float, linha: float, max_k: int = 40) -> float:
    """P(total > linha) para uma Poisson de média lam (linha ex.: 2.5)."""
    corte = int(linha)
    return 1 - sum(poisson(k, lam) for k in range(corte + 1))


def analisar_gols(casa: Time, fora: Time, liga: Liga, max_gols: int = 10) -> dict:
    lam_c = casa.gols_pro * fora.gols_contra / liga.gols_casa
    lam_f = fora.gols_pro * casa.gols_contra / liga.gols_fora
    p_casa = p_empate = p_fora = p_btts = 0.0
    for i in range(max_gols + 1):
        for j in range(max_gols + 1):
            p = poisson(i, lam_c) * poisson(j, lam_f)
            if i > j:
                p_casa += p
            elif i == j:
                p_empate += p
            else:
                p_fora += p
            if i > 0 and j > 0:
                p_btts += p
    total = lam_c + lam_f
    return {
        "xg_casa": lam_c, "xg_fora": lam_f,
        "casa": p_casa, "empate": p_empate, "fora": p_fora,
        "btts": p_btts,
        "over1.5": prob_over(total, 1.5),
        "over2.5": prob_over(total, 2.5),
        "over3.5": prob_over(total, 3.5),
    }


def analisar_escanteios(casa: Time, fora: Time, liga: Liga) -> dict:
    lam_c = casa.esc_pro * fora.esc_contra / liga.esc_por_time
    lam_f = fora.esc_pro * casa.esc_contra / liga.esc_por_time
    total = lam_c + lam_f
    return {
        "esc_total": total,
        "over8.5": prob_over(total, 8.5),
        "over9.5": prob_over(total, 9.5),
        "over10.5": prob_over(total, 10.5),
    }


def confianca(casa: Time, fora: Time, prob: float) -> str:
    amostra = min(casa.jogos, fora.jogos)
    if amostra < 8:
        return "BAIXA (poucos jogos de amostra)"
    if prob >= 0.65 and amostra >= 15:
        return "ALTA"
    if prob >= 0.55:
        return "MÉDIA"
    return "BAIXA"


def valor(prob: float, odd: float) -> float:
    """Vantagem esperada sobre a odd do mercado (>0 = há valor)."""
    return prob * odd - 1


def relatorio(casa: Time, fora: Time, liga: Liga, odds: dict | None = None,
              incluir_escanteios: bool = True) -> str:
    g = analisar_gols(casa, fora, liga)
    e = analisar_escanteios(casa, fora, liga) if incluir_escanteios else None
    mercados = {
        f"Vitória {casa.nome}": g["casa"], "Empate": g["empate"],
        f"Vitória {fora.nome}": g["fora"],
        "Mais de 2.5 gols": g["over2.5"], "Ambas marcam": g["btts"],
    }
    if e:
        mercados["Mais de 9.5 escanteios"] = e["over9.5"]
    melhor, p_melhor = max(mercados.items(), key=lambda x: x[1])
    linhas = [
        f"BRFUTEBOL | {casa.nome} x {fora.nome}",
        f"Gols esperados: {g['xg_casa']:.2f} x {g['xg_fora']:.2f}",
        f"Vitória: {casa.nome} {g['casa']:.0%} | Empate {g['empate']:.0%} | {fora.nome} {g['fora']:.0%}",
        f"Gols: +1.5 {g['over1.5']:.0%} | +2.5 {g['over2.5']:.0%} | +3.5 {g['over3.5']:.0%} | Ambas marcam {g['btts']:.0%}",
        f"Mercado mais provável: {melhor} ({p_melhor:.0%}) | Confiança: {confianca(casa, fora, p_melhor)}",
    ]
    if e:
        linhas.insert(4, f"Escanteios (média {e['esc_total']:.1f}): +8.5 {e['over8.5']:.0%} | +9.5 {e['over9.5']:.0%} | +10.5 {e['over10.5']:.0%}")
    if odds:
        for nome, odd in odds.items():
            if nome in mercados:
                v = valor(mercados[nome], odd)
                linhas.append(f"Odd {nome} {odd}: {'COM valor' if v > 0 else 'sem valor'} ({v:+.0%})")
    linhas.append("Aviso: estimativa estatística, sem garantia de resultado. Maiores de 18 anos.")
    return "\n".join(linhas)


# =====================================================================
#  BRFUTEBOL - gera o site (site/index.html) com as análises do dia
# =====================================================================
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

BASE = "https://api.football-data.org/v4"
PAUSA = 6.5          # plano grátis: 10 consultas por minuto
SUAVIZACAO = 6       # quanto maior, mais a média da liga pesa em times com poucos jogos
COMPETICOES = {
    "BSA": "Brasileirão Série A", "PL": "Premier League", "PD": "La Liga",
    "SA": "Serie A (Itália)", "BL1": "Bundesliga", "FL1": "Ligue 1",
    "PPL": "Primeira Liga", "DED": "Eredivisie", "ELC": "Championship",
    "CL": "Champions League",
}


class Cliente:
    def __init__(self, token):
        self.token = token
        self.cache = {}

    def get(self, caminho, params=None):
        url = BASE + caminho + ("?" + urllib.parse.urlencode(params) if params else "")
        if url in self.cache:
            return self.cache[url]
        req = urllib.request.Request(url, headers={"X-Auth-Token": self.token})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                corpo = json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(f"Erro {e.code} da API football-data.org ao chamar {caminho}")
        except urllib.error.URLError as e:
            sys.exit(f"Falha de conexão: {e}")
        self.cache[url] = corpo
        time.sleep(PAUSA)
        return corpo


def tabelas(cli, codigo):
    corpo = cli.get(f"/competitions/{codigo}/standings")
    por_tipo = {}
    for bloco in corpo.get("standings", []):
        por_tipo.setdefault(bloco.get("type"), []).extend(bloco.get("table", []))
    return por_tipo


def media_liga(por_tipo):
    def razao(linhas):
        j = sum(l["playedGames"] for l in linhas)
        g = sum(l["goalsFor"] for l in linhas)
        return g / j if j else None

    casa = razao(por_tipo.get("HOME", []))
    fora = razao(por_tipo.get("AWAY", []))
    total = razao(por_tipo.get("TOTAL", []))
    return Liga(gols_casa=casa or total or 1.4, gols_fora=fora or total or 1.1,
                esc_por_time=5.0)


def montar_time(por_tipo, time_id, nome, mandante, liga):
    """Média do time puxada para a média da liga quando há poucos jogos."""
    tipo = "HOME" if mandante else "AWAY"
    linhas = por_tipo.get(tipo) or por_tipo.get("TOTAL", [])
    base_pro = liga.gols_casa if mandante else liga.gols_fora
    base_contra = liga.gols_fora if mandante else liga.gols_casa
    for l in linhas:
        if l["team"]["id"] == time_id and l["playedGames"] > 0:
            n = l["playedGames"]
            peso = n / (n + SUAVIZACAO)
            pro = peso * (l["goalsFor"] / n) + (1 - peso) * base_pro
            contra = peso * (l["goalsAgainst"] / n) + (1 - peso) * base_contra
            return Time(nome, n, pro, contra, 5.0, 5.0)
    return Time(nome, 0, base_pro, base_contra, 5.0, 5.0)


def agora_brasilia():
    return datetime.utcnow() - timedelta(hours=3)


def analisar(token):
    cli = Cliente(token)
    hoje = agora_brasilia().date()
    corpo = cli.get("/matches", {"dateFrom": str(hoje),
                                 "dateTo": str(hoje + timedelta(days=3))})
    jogos = []
    for m in corpo.get("matches", []):
        cod = m["competition"]["code"]
        if cod not in COMPETICOES or m["status"] not in ("SCHEDULED", "TIMED"):
            continue
        local = datetime.strptime(m["utcDate"], "%Y-%m-%dT%H:%M:%SZ") - timedelta(hours=3)
        if local.date() in (hoje, hoje + timedelta(days=1)):
            jogos.append((local, cod, m))
    jogos.sort(key=lambda x: x[0])

    cache_tab, saida = {}, []
    for local, cod, m in jogos:
        if cod not in cache_tab:
            t = tabelas(cli, cod)
            cache_tab[cod] = (t, media_liga(t))
        t, liga = cache_tab[cod]
        c, f = m["homeTeam"], m["awayTeam"]
        casa = montar_time(t, c["id"], c.get("shortName") or c["name"], True, liga)
        fora = montar_time(t, f["id"], f.get("shortName") or f["name"], False, liga)
        g = analisar_gols(casa, fora, liga)
        melhor = max(g["casa"], g["empate"], g["fora"], g["over2.5"], g["btts"])
        saida.append({
            "dia": "Hoje" if local.date() == hoje else "Amanhã",
            "h": f"{local:%H:%M}", "liga": COMPETICOES[cod],
            "c": casa.nome, "f": fora.nome,
            "xc": round(g["xg_casa"], 2), "xf": round(g["xg_fora"], 2),
            "p": [round(100 * g["casa"]), round(100 * g["empate"]), round(100 * g["fora"])],
            "btts": round(100 * g["btts"]),
            "o": [round(100 * g["over1.5"]), round(100 * g["over2.5"]), round(100 * g["over3.5"])],
            "conf": confianca(casa, fora, melhor).split()[0].capitalize(),
        })
    return saida


MODELO = r'''<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>BRFUTEBOL | Análises de futebol</title>
<style>
:root{--bg:#f3f6f4;--card:#fff;--ink:#14231b;--mute:#5d6f64;--line:#dbe5de;--g:#0b7a3b;--y:#f5c400;--b:#1d4ed8;--dr:#9aa8a0;--chip:#eaf3ee}
@media (prefers-color-scheme:dark){:root{--bg:#0d1612;--card:#15231c;--ink:#eaf3ee;--mute:#9db0a5;--line:#243a2f;--chip:#1c3026;--dr:#5d6f64;color-scheme:dark}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;line-height:1.4}
header{background:linear-gradient(135deg,#075c2c,#0b7a3b 60%,#0f8f45);color:#fff;padding:calc(22px + env(safe-area-inset-top,0px)) 18px 28px}
.wrap{max-width:720px;margin:0 auto}
.brand{display:flex;align-items:center;gap:12px}
.brand svg{width:54px;height:54px;flex:none}
.brand h1{margin:0;font-size:1.7rem;letter-spacing:.04em;font-weight:800}
.brand h1 span{color:var(--y)}
.tag{margin:10px 0 0;opacity:.92;font-size:.98rem}
.pill{display:inline-block;margin-top:14px;background:rgba(255,255,255,.16);border-radius:99px;padding:5px 12px;font-size:.82rem}
main{padding:16px 14px 8px;margin-top:-14px}
h3.dia{margin:18px 4px 10px;font-size:1rem;color:var(--mute);text-transform:uppercase;letter-spacing:.06em}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:14px;box-shadow:0 4px 14px rgba(0,0,0,.06)}
.top{display:flex;justify-content:space-between;color:var(--mute);font-size:.8rem;margin-bottom:8px;gap:8px}
.teams{font-size:1.12rem;font-weight:700;margin:0 0 10px}
.teams em{font-style:normal;color:var(--mute);font-weight:500;padding:0 4px}
.xg{font-size:.85rem;color:var(--mute);margin-bottom:10px}
.xg b{color:var(--ink)}
.bar{display:flex;height:12px;border-radius:99px;overflow:hidden;background:var(--line)}
.bar i{display:block;height:100%}
.leg{display:flex;justify-content:space-between;font-size:.82rem;margin:7px 0 12px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.chip{background:var(--chip);border-radius:8px;padding:5px 9px;font-size:.8rem}
.chip b{color:var(--g)}
.best{display:flex;align-items:center;gap:8px;background:var(--y);color:#2a2200;border-radius:10px;padding:9px 12px;font-weight:700;font-size:.9rem}
.best small{font-weight:500;margin-left:auto;text-align:right}
.vazio{text-align:center;color:var(--mute);padding:30px 10px}
footer{padding:6px 18px calc(30px + env(safe-area-inset-bottom,0px));color:var(--mute);font-size:.78rem;text-align:center}
footer p{margin:6px auto;max-width:560px}
</style>
</head>
<body>
<header><div class="wrap">
<div class="brand">
<svg viewBox="0 0 64 64" role="img" aria-label="Logo BRFUTEBOL"><circle cx="32" cy="32" r="30" fill="#fff"/><circle cx="32" cy="32" r="30" fill="none" stroke="#f5c400" stroke-width="4"/><polygon points="32,20 43,28 39,41 25,41 21,28" fill="#0b7a3b"/><g stroke="#0b7a3b" stroke-width="2.5" stroke-linecap="round"><path d="M32 20V8M43 28l11-4M39 41l7 10M25 41l-7 10M21 28L10 24"/></g></svg>
<h1>BR<span>FUTEBOL</span></h1>
</div>
<p class="tag">Análises estatísticas de futebol, com probabilidades claras para cada jogo.</p>
<span class="pill">Atualizado em __ATUALIZADO__ (Brasília)</span>
</div></header>
<main><div class="wrap" id="lista"></div></main>
<footer><div class="wrap">
<p>As análises são estimativas estatísticas e não garantem resultado. Conteúdo para maiores de 18 anos. Jogue com responsabilidade.</p>
<p>Fonte dos dados: football-data.org.</p>
</div></footer>
<script>
var JOGOS=__DADOS__;
function melhor(j){
 var m=[["Vitória "+j.c,j.p[0]],["Empate",j.p[1]],["Vitória "+j.f,j.p[2]],["Mais de 2.5 gols",j.o[1]],["Ambas marcam",j.btts]];
 m.sort(function(a,b){return b[1]-a[1]});return m[0];
}
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var html="",dia="";
JOGOS.forEach(function(j){
 if(j.dia!==dia){dia=j.dia;html+='<h3 class="dia">'+esc(dia)+'</h3>';}
 var b=melhor(j);
 html+='<article class="card"><div class="top"><span>'+esc(j.liga)+'</span><span>'+j.h+' (Brasília)</span></div>'+
 '<h2 class="teams">'+esc(j.c)+'<em>x</em>'+esc(j.f)+'</h2>'+
 '<div class="xg">Gols esperados: <b>'+j.xc.toFixed(2)+'</b> x <b>'+j.xf.toFixed(2)+'</b></div>'+
 '<div class="bar"><i style="width:'+j.p[0]+'%;background:var(--g)"></i><i style="width:'+j.p[1]+'%;background:var(--dr)"></i><i style="width:'+j.p[2]+'%;background:var(--b)"></i></div>'+
 '<div class="leg"><span>Casa <b>'+j.p[0]+'%</b></span><span>Empate <b>'+j.p[1]+'%</b></span><span>Fora <b>'+j.p[2]+'%</b></span></div>'+
 '<div class="chips"><span class="chip">+1.5 gols <b>'+j.o[0]+'%</b></span><span class="chip">+2.5 gols <b>'+j.o[1]+'%</b></span><span class="chip">+3.5 gols <b>'+j.o[2]+'%</b></span><span class="chip">Ambas marcam <b>'+j.btts+'%</b></span></div>'+
 '<div class="best">★ '+esc(b[0])+'<small>'+b[1]+'% · confiança '+esc(j.conf.toLowerCase())+'</small></div></article>';
});
if(!JOGOS.length){html='<p class="vazio">Sem jogos agendados para hoje e amanhã nas competições acompanhadas.</p>';}
document.getElementById("lista").innerHTML=html;
</script>
</body>
</html>
'''


def pagina(jogos, atualizado):
    dados = json.dumps(jogos, ensure_ascii=False).replace("</", "<\\/")
    return MODELO.replace("__DADOS__", dados).replace("__ATUALIZADO__", atualizado)


if __name__ == "__main__":
    token = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        sys.exit("Falta o segredo FOOTBALL_DATA_TOKEN (veja o passo a passo).")
    jogos = analisar(token)
    os.makedirs("site", exist_ok=True)
    agora = agora_brasilia().strftime("%d/%m/%Y %H:%M")
    open("site/index.html", "w", encoding="utf-8").write(pagina(jogos, agora))
    print(f"Site gerado com {len(jogos)} jogos.")
