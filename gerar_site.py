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
    "CL": "Champions League", "PD": "La Liga", "FL1": "Ligue 1", "ELC": "Championship",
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


def analisar(cli, hist):
    hoje = agora_brasilia().date()
    corpo = cli.get("/matches", {"dateFrom": str(hoje),
                                 "dateTo": str(hoje + timedelta(days=3))})
    jogos = []
    for m in corpo.get("matches", []):
        cod = m["competition"]["code"]
        if cod not in COMPETICOES or m["status"] not in ("SCHEDULED", "TIMED"):
            continue
        local = datetime.strptime(m["utcDate"], "%Y-%m-%dT%H:%M:%SZ") - timedelta(hours=3)
        if local.date() in (hoje, hoje + timedelta(days=1), hoje + timedelta(days=2)):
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
        mercados = {
            f"Vitória {casa.nome}": g["casa"], "Empate": g["empate"],
            f"Vitória {fora.nome}": g["fora"],
            "Mais de 2.5 gols": g["over2.5"], "Ambas marcam": g["btts"],
        }
        melhor_nome, melhor_prob = max(mercados.items(), key=lambda x: x[1])
        registrar_historico(hist, m, casa.nome, fora.nome, melhor_nome, melhor_prob)
        saida.append({
            "dia": "Hoje" if local.date() == hoje else "Amanhã" if local.date() == hoje + timedelta(days=1) else "Depois",
            "h": f"{local:%H:%M}", "liga": COMPETICOES[cod],
            "c": casa.nome, "f": fora.nome,
            "xc": round(g["xg_casa"], 2), "xf": round(g["xg_fora"], 2),
            "p": [round(100 * g["casa"]), round(100 * g["empate"]), round(100 * g["fora"])],
            "btts": round(100 * g["btts"]),
            "o": [round(100 * g["over1.5"]), round(100 * g["over2.5"]), round(100 * g["over3.5"])],
            "conf": confianca(casa, fora, melhor_prob).split()[0].capitalize(),
        })
    return saida


HIST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "historico.json")


def carregar_historico():
    if os.path.exists(HIST_PATH):
        try:
            return json.load(open(HIST_PATH, encoding="utf-8"))
        except Exception:
            return []
    return []


def salvar_historico(hist):
    MAX = 500
    if len(hist) > MAX:
        hist = hist[-MAX:]
    json.dump(hist, open(HIST_PATH, "w", encoding="utf-8"), ensure_ascii=False)


def registrar_historico(hist, m, casa_nome, fora_nome, mercado, prob):
    """Guarda o palpite de um jogo pra depois conferir se acertou."""
    if any(h["id"] == m["id"] for h in hist):
        return
    hist.append({
        "id": m["id"], "data": m["utcDate"][:10],
        "casa": casa_nome, "fora": fora_nome,
        "mercado": mercado, "prob": round(100 * prob),
        "resultado": None,
    })


def tentar_jogo(cli, match_id):
    url = f"{BASE}/matches/{match_id}"
    req = urllib.request.Request(url, headers={"X-Auth-Token": cli.token})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            corpo = json.load(r)
    except Exception:
        corpo = None
    time.sleep(PAUSA)
    return corpo


def avaliar_mercado(mercado, casa, fora, gc, gf):
    if mercado == f"Vitória {casa}":
        return gc > gf
    if mercado == f"Vitória {fora}":
        return gf > gc
    if mercado == "Empate":
        return gc == gf
    if mercado == "Mais de 2.5 gols":
        return (gc + gf) > 2.5
    if mercado == "Ambas marcam":
        return gc > 0 and gf > 0
    return None


def resolver_historico(cli, hist, limite=12):
    """Confere, no máximo `limite` jogos pendentes por execução, se o palpite acertou."""
    hoje = str(agora_brasilia().date())
    pendentes = [h for h in hist if h["resultado"] is None and h["data"] <= hoje]
    for h in pendentes[:limite]:
        corpo = tentar_jogo(cli, h["id"])
        if not corpo or corpo.get("status") != "FINISHED":
            continue
        ft = (corpo.get("score") or {}).get("fullTime") or {}
        gc, gf = ft.get("home"), ft.get("away")
        if gc is None or gf is None:
            continue
        h["resultado"] = avaliar_mercado(h["mercado"], h["casa"], h["fora"], gc, gf)


def calcular_stats(hist):
    resolvidos = [h for h in hist if h["resultado"] is not None]
    acertos = sum(1 for h in resolvidos if h["resultado"])
    total = len(resolvidos)
    pct = round(100 * acertos / total) if total else None
    return {"pct": pct, "acertos": acertos, "total": total}


def carregar_modelo():
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelo.html")
    if not os.path.exists(caminho):
        sys.exit("Falta o arquivo modelo.html no repositório.")
    return open(caminho, encoding="utf-8").read()


def pagina(jogos, atualizado, stats):
    dados = json.dumps(jogos, ensure_ascii=False).replace("</", "<\\/")
    stats_json = json.dumps(stats, ensure_ascii=False)
    return (carregar_modelo()
            .replace("__DADOS__", dados)
            .replace("__ATUALIZADO__", atualizado)
            .replace("__STATS__", stats_json))


if __name__ == "__main__":
    token = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        sys.exit("Falta o segredo FOOTBALL_DATA_TOKEN (veja o passo a passo).")
    cli = Cliente(token)
    hist = carregar_historico()
    resolver_historico(cli, hist)
    jogos = analisar(cli, hist)
    salvar_historico(hist)
    stats = calcular_stats(hist)
    os.makedirs("site", exist_ok=True)
    agora = agora_brasilia().strftime("%d/%m/%Y %H:%M")
    open("site/index.html", "w", encoding="utf-8").write(pagina(jogos, agora, stats))
    if stats["total"]:
        print(f"Site gerado com {len(jogos)} jogos. Histórico: {stats['acertos']}/{stats['total']} ({stats['pct']}%).")
    else:
        print(f"Site gerado com {len(jogos)} jogos. Ainda sem histórico resolvido.")
