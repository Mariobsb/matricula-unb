"""Reconhecimento do SIGAA/UnB antes da matricula extraordinaria.

Nao envia credenciais. Apenas mede offset de relogio, latencia e inspeciona
paginas publicas para descobrir estrutura de formularios e protecoes.
"""

import email.utils
import statistics
import sys
import time

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36")

ALVOS = {
    "sig":  "https://sig.unb.br/sigaa/verTelaLogin.do",
    "cas":  "https://autenticacao.unb.br/sso-server/login",
    "pub":  "https://sig.unb.br/sigaa/public/home.jsf",
}


def medir_offset(url, n=7):
    """Compara o header Date do servidor com o relogio local.

    Corrige pelo RTT/2 (metade do tempo de ida e volta) para estimar o
    instante em que o servidor gerou o header.
    """
    s = requests.Session()
    s.headers["User-Agent"] = UA
    offsets, latencias = [], []
    for _ in range(n):
        t0 = time.time()
        try:
            r = s.get(url, timeout=10, allow_redirects=False)
        except Exception as e:  # noqa: BLE001
            print(f"    falha: {type(e).__name__}: {e}")
            continue
        t1 = time.time()
        data = r.headers.get("Date")
        if not data:
            continue
        srv = email.utils.parsedate_to_datetime(data).timestamp()
        # header Date tem resolucao de 1s; o meio do RTT e a melhor estimativa
        local_meio = (t0 + t1) / 2
        offsets.append(srv - local_meio)
        latencias.append((t1 - t0) * 1000)
        time.sleep(0.4)
    return offsets, latencias, r if offsets else None


def main():
    print("=" * 70)
    print("RECON SIGAA UnB -", time.strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 70)

    for nome, url in ALVOS.items():
        print(f"\n### {nome}: {url}")
        offsets, lats, r = medir_offset(url)
        if not offsets:
            print("    sem resposta utilizavel")
            continue
        print(f"    status final : {r.status_code}")
        print(f"    servidor     : {r.headers.get('Server', '?')}")
        print(f"    offset (s)   : mediana={statistics.median(offsets):+.2f} "
              f"min={min(offsets):+.2f} max={max(offsets):+.2f}")
        print(f"    latencia (ms): mediana={statistics.median(lats):.0f} "
              f"min={min(lats):.0f} max={max(lats):.0f}")
        interessantes = [
            "Set-Cookie", "Location", "X-Powered-By", "Cache-Control",
            "CF-RAY", "X-Frame-Options", "Content-Security-Policy",
            "Retry-After", "X-RateLimit-Limit",
        ]
        for h in interessantes:
            if h in r.headers:
                print(f"    {h:<24}: {r.headers[h][:110]}")

    print("\n### robots.txt")
    for base in ("https://sig.unb.br", "https://autenticacao.unb.br"):
        try:
            r = requests.get(f"{base}/robots.txt", timeout=10,
                             headers={"User-Agent": UA})
            print(f"  {base} -> {r.status_code}")
            if r.status_code == 200:
                print("   " + r.text[:400].replace("\n", "\n   "))
        except Exception as e:  # noqa: BLE001
            print(f"  {base} -> {type(e).__name__}")

    print("\n### sequencia de redirects do login SIGAA")
    s = requests.Session()
    s.headers["User-Agent"] = UA
    try:
        r = s.get("https://sig.unb.br/sigaa/login/cas", timeout=15)
        for h in [*r.history, r]:
            print(f"  {h.status_code} {h.url[:120]}")
        print(f"  cookies na sessao: {list(s.cookies.keys())}")
    except Exception as e:  # noqa: BLE001
        print(f"  erro: {type(e).__name__}: {e}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
