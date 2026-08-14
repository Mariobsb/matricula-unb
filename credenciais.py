"""Cofre de credenciais multi-conta, no cofre do Windows (keyring/DPAPI).

Segredos (login, senha, CPF, nascimento) NUNCA ficam em texto puro nem no
banco/arquivos versionados — vão para o Windows Credential Manager via keyring.
O indice (dados/contas.json) guarda so o que nao e segredo: matricula, nome e
qual conta esta ativa.

Rodar para outro aluno = adicionar a conta dele e torna-la ativa. Cada conta
tem seu proprio perfil de navegador (sessao isolada) e seus proprios dados
academicos (dados/aluno_<matricula>.json), quando existirem.
"""

from __future__ import annotations

import json
from pathlib import Path

import keyring

SERVICO = "matricula-bot-unb"
RAIZ = Path(__file__).resolve().parent
_ARQ = RAIZ / "dados" / "contas.json"
_CAMPOS = ("login", "senha", "cpf", "nascimento")


def _idx() -> dict:
    if _ARQ.exists():
        return json.loads(_ARQ.read_text(encoding="utf-8"))
    return {"contas": {}, "ativa": None}


def _salvar_idx(d: dict) -> None:
    _ARQ.parent.mkdir(exist_ok=True)
    _ARQ.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def listar() -> dict:
    """{'contas': {matricula: {nome, tem_segredo}}, 'ativa': matricula}."""
    d = _idx()
    for mat, info in d["contas"].items():
        info["tem_segredo"] = bool(keyring.get_password(SERVICO, f"{mat}:senha"))
    return d


def adicionar(matricula: str, nome: str, login: str, senha: str,
              cpf: str = "", nascimento: str = "", ativar: bool = True) -> None:
    matricula = matricula.strip()
    keyring.set_password(SERVICO, f"{matricula}:login", login.strip())
    keyring.set_password(SERVICO, f"{matricula}:senha", senha)
    keyring.set_password(SERVICO, f"{matricula}:cpf", cpf.strip())
    keyring.set_password(SERVICO, f"{matricula}:nascimento", nascimento.strip())
    d = _idx()
    d["contas"][matricula] = {"nome": nome.strip()}
    if ativar or d["ativa"] is None:
        d["ativa"] = matricula
    _salvar_idx(d)


def remover(matricula: str) -> None:
    for c in _CAMPOS:
        try:
            keyring.delete_password(SERVICO, f"{matricula}:{c}")
        except Exception:  # noqa: BLE001
            pass
    d = _idx()
    d["contas"].pop(matricula, None)
    if d["ativa"] == matricula:
        d["ativa"] = next(iter(d["contas"]), None)
    _salvar_idx(d)


def definir_ativa(matricula: str) -> bool:
    d = _idx()
    if matricula not in d["contas"]:
        return False
    d["ativa"] = matricula
    _salvar_idx(d)
    return True


def ativa() -> str | None:
    return _idx().get("ativa")


def obter(matricula: str | None = None) -> dict:
    """Credenciais no formato que o motor (bot.py) espera. Le do cofre."""
    matricula = matricula or ativa()
    if not matricula:
        return {}
    g = lambda c: keyring.get_password(SERVICO, f"{matricula}:{c}") or ""  # noqa: E731
    return {"SIGAA_USER": g("login"), "SIGAA_PASS": g("senha"),
            "SIGAA_CPF": g("cpf"), "SIGAA_NASC": g("nascimento"),
            "_matricula": matricula}


def perfil_navegador(matricula: str | None = None) -> Path:
    matricula = matricula or ativa() or "default"
    return RAIZ / f"perfil-{matricula}"


def dados_aluno_path(matricula: str | None = None) -> Path | None:
    """Arquivo academico da conta, se existir (senao None -> perfil minimo)."""
    matricula = matricula or ativa()
    esp = RAIZ / "dados" / f"aluno_{matricula}.json"
    if esp.exists():
        return esp
    # conta única: usa o dados_aluno.json cujo campo "matricula" bate com a conta
    # (o robô também o mantém sincronizado sozinho pelo botão Atualizar).
    padrao = RAIZ / "dados" / "dados_aluno.json"
    if padrao.exists():
        try:
            import json
            if json.loads(padrao.read_text(encoding="utf-8")).get("matricula") == matricula:
                return padrao
        except Exception:  # noqa: BLE001
            pass
    return None


def importar_env_se_vazio() -> str | None:
    """Primeira execucao: migra o .env para o cofre como a conta do usuario.
    A matricula e o proprio login do SIGAA; o nome vem de SIGAA_NOME (ou o login)."""
    d = _idx()
    if d["contas"]:
        return d["ativa"]
    env = RAIZ / ".env"
    if not env.exists():
        return None
    campos = {}
    for linha in env.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            k, v = linha.split("=", 1)
            campos[k.strip()] = v.strip().strip('"').strip("'")
    login = campos.get("SIGAA_USER", "")
    if not login:
        return None
    matricula = campos.get("SIGAA_MATRICULA", "") or login
    nome = campos.get("SIGAA_NOME", "") or login
    adicionar(matricula, nome, login,
              campos.get("SIGAA_PASS", ""), campos.get("SIGAA_CPF", ""),
              campos.get("SIGAA_NASC", ""), ativar=True)
    return matricula
