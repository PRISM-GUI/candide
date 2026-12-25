"""LaTeX formulas in a Markdown text. One with lines of its own is a picture (formula_pictures.py draws it), its words those
that show until it is drawn, or when it cannot be. One among words is plain text when that says it as well: $x_i^2 \\le y$ is
xᵢ² ≤ y; else, with a fraction, a root, bounds, it is a picture at the letters' height."""

from __future__ import annotations

import re
from collections.abc import Callable

from candide.core.formula_pictures import FORMULA, address_of

_NAMES = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ",
    "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ",
    "tau": "τ", "upsilon": "υ", "phi": "ϕ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ",
    "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮", "partial": "∂", "nabla": "∇", "infty": "∞", "hbar": "ℏ", "ell": "ℓ",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "sim": "∼", "equiv": "≡", "propto": "∝",
    "ll": "≪", "gg": "≫", "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "ast": "∗", "circ": "∘", "oplus": "⊕", "otimes": "⊗",
    "in": "∈", "notin": "∉", "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩", "emptyset": "∅", "forall": "∀", "exists": "∃",
    "neg": "¬", "land": "∧", "lor": "∨", "wedge": "∧", "vee": "∨", "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒",
    "Leftrightarrow": "⇔", "leftrightarrow": "↔", "mapsto": "↦", "implies": "⟹", "iff": "⟺", "perp": "⊥", "parallel": "∥", "mid": "|",
    "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "dagger": "†", "degree": "°", "prime": "′",
    "ldots": "…", "dots": "…", "cdots": "⋯", "quad": "  ", "qquad": "    ", "lVert": "‖", "rVert": "‖", "Vert": "‖", "vert": "|", "vdots": "⋮",
}
_BARE = {
    "displaystyle", "textstyle", "left", "right", "limits", "nolimits", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "nonumber", "hline",
}
_AROUND = {"mathbf", "mathrm", "mathit", "mathcal", "mathsf", "text", "textbf", "textrm", "textit", "operatorname", "boldsymbol", "bm", "mbox", "boxed", "phantom"}
_ACCENTS = {"hat": "\u0302", "widehat": "\u0302", "bar": "\u0304", "overline": "\u0304", "tilde": "\u0303", "widetilde": "\u0303", "dot": "\u0307", "ddot": "\u0308", "vec": "\u20d7"}
_BLACKBOARD = dict(zip("CHNPQRZE", "ℂℍℕℙℚℝℤ𝔼"))
_RAISED = dict(zip("0123456789+-−=()abcdefghijklmnoprstuvwxyzT∗′†", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵀ*′†"))
_LOWERED = dict(zip("0123456789+-−=()aehijklmnoprstuvxβγρφχ", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓᵦᵧᵨᵩᵪ"))
_TOKEN = re.compile(r"\\[A-Za-z]+\*?|\\.|\s+|.", re.DOTALL)
_MATHS = re.compile(r"(?:`{3,}|~{3,})[ \t]*math[ \t]*\n(.*?)\n?[ \t]*(?:`{3,}|~{3,})?", re.DOTALL)
_BEFORE = re.compile(rf"(?<=\S)(\n[ \t]*!\[[^\n]*\]\({FORMULA}(?!\.))")  # it begins a line of its own, whatever is above
# What a line of text says badly: those commands, an index or a power its letters have no small form for.
_NEEDS_ROOM = re.compile(r"\\(?:[dt]?frac|binom|sqrt|begin|over|under|wide|x(?:right|left)arrow|substack|[bB]igg?\b|left\b)")
_BADLY_SAID = re.compile(r"[\^_]")
_DEEPEST = 40
_LONGEST = 5000

_FORMULA = re.compile(
    r"(?P<code>^(?P<fence>`{3,}|~{3,}).*?(?:^(?P=fence)|\Z)|(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)|\\\$)"
    r"|\$\$(?P<shown>(?:(?!\n[ \t]*\n).)+?)\$\$"
    r"|(?P<named>\\begin\{(?P<kind>equation|align|gather|eqnarray)\*?\}.+?\\end\{(?P=kind)\*?\})"
    r"|(?<![\w$])\$(?P<inside>(?=\S)[^$`\n]*?[^\s$`\\])\$(?!\w)|(?<![A-Za-z$])\$(?P<sure>[^$`\n]*[\\^][^$`\n]*)\$(?!\d)",
    re.DOTALL | re.MULTILINE,
)


def escaped(text: str) -> str:
    """Words as Markdown writes them, whatever they hold."""
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


def with_formulas(markdown: str, escaped: Callable[[str], str] = escaped) -> str:
    """Code is left alone, but for GitHub's blocks of ```math. The lines of the text
    are as many as before: a page follows its editor by them."""

    def said(found: re.Match) -> str:
        maths = _MATHS.fullmatch(found["code"] or "")
        if found["code"] and not maths:
            return found[0]
        whole = maths[1] if maths else found["shown"] or found["named"]
        if whole is None:
            return in_line(found["inside"] or found["sure"], escaped)
        return picture(whole, escaped) + "  " + "\n" * found[0].count("\n")

    if not any(sign in markdown for sign in ("$", "\\begin", "math")):
        return markdown
    return _BEFORE.sub(r"  \1", _FORMULA.sub(said, markdown))


def picture(latex: str, escaped: Callable[[str], str]) -> str:
    """A formula of its own, in Markdown."""
    words = "; ".join(line for line in readable(latex).split("\n") if line.strip())
    return f"![{escaped(words)}]({address_of(latex.strip())})" if latex.strip() else ""


def in_line(latex: str, escaped: Callable[[str], str]) -> str:
    """A formula among words."""
    words = readable(latex)
    if not _NEEDS_ROOM.search(latex) and not _BADLY_SAID.search(words):
        return escaped(words)
    return f"![{escaped(words)}]({address_of(latex.strip(), in_line=True)})"


def readable(latex: str) -> str:
    if len(latex) > _LONGEST:
        return latex
    try:
        words = _Reader(_TOKEN.findall(latex)).read()
    except RecursionError:
        return latex
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in words.split("\n")).strip()


class _Reader:
    def __init__(self, tokens: list[str]):
        self._tokens = tokens
        self._at = 0

    def read(self, end: str = "", depth: int = 0) -> str:
        """Up to `end`, or all."""
        words: list[str] = []
        while self._at < len(self._tokens):
            token = self._next()
            if token == end:
                break
            words.append(self._word(token, depth))
        return "".join(words)

    def _next(self) -> str:
        self._at += 1
        return self._tokens[self._at - 1]

    def _argument(self, depth: int) -> str:
        while self._at < len(self._tokens) and self._tokens[self._at].isspace():
            self._at += 1
        if self._at >= len(self._tokens):
            return ""
        return self._word(self._next(), depth + 1)

    def _word(self, token: str, depth: int) -> str:
        if depth > _DEEPEST:
            return token
        if token == "{":
            return self.read("}", depth + 1)
        if token in "^_":
            return _moved(self._argument(depth), _RAISED if token == "^" else _LOWERED, token)
        if token.startswith("\\") and len(token) > 1:
            return self._command(token[1:].rstrip("*"), depth)
        return {"~": " ", "&": " ", "'": "′"}.get(token, " " if token.isspace() else token)

    def _command(self, name: str, depth: int) -> str:
        if name in _NAMES:
            return _NAMES[name]
        if name in _BARE:
            return ""
        if name in ("frac", "dfrac", "tfrac"):
            return f"{_grouped(self._argument(depth))}/{_grouped(self._argument(depth))}"
        if name == "sqrt":
            return f"√{_grouped(self._argument(depth))}"
        if name == "mathbb":
            return "".join(_BLACKBOARD.get(letter, letter) for letter in self._argument(depth))
        if name in _ACCENTS:
            word = self._argument(depth)
            return word + _ACCENTS[name] if len(word) == 1 else f"{name}({word})"
        if name in _AROUND:
            return self._argument(depth)
        if name in ("begin", "end", "label", "tag"):
            self._argument(depth)
            return ""
        if name == "\\":
            return "\n"
        if len(name) > 1:
            return f"{name} " if self._at < len(self._tokens) and self._tokens[self._at] == "{" else name
        return name if name in "{}$%#&_|" else " "


def _moved(word: str, letters: dict[str, str], sign: str) -> str:
    """Raised or lowered when each letter can be; else after the sign."""
    if word and all(letter in letters for letter in word):
        return "".join(letters[letter] for letter in word)
    return f"{sign}{word if len(word) == 1 else f'({word})'}"


def _grouped(word: str) -> str:
    return word if re.fullmatch(r"√?\w*|[^\W\d_][⁰-⁹₀-₉²³¹ᵢ-ᵪ]*", word) else f"({word})"
