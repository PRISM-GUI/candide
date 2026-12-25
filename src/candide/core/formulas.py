"""LaTeX formulas as Markdown. One with lines of its own is a picture (formula_pictures.py draws it), its words those
that show until it is drawn, or when it cannot be. One among words is plain text when that says it as well: $x_i^2 \\le y$ is
xᵢ² ≤ y; else, with a fraction, a root, bounds, it is a picture at the letters' height."""

from __future__ import annotations

import re
from collections.abc import Callable

from candide.core.formula_pictures import address_of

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
# What a line of text says badly: those commands, an index or a power its letters have no small form for.
_NEEDS_ROOM = re.compile(r"\\(?:[dt]?frac|binom|sqrt|begin|over|under|wide|x(?:right|left)arrow|substack|[bB]igg?\b|left\b)")
_BADLY_SAID = re.compile(r"[\^_]")
# Those that show all they are given, beside the names above. Others may hide it (`\phantom`), or write it in white, very small, aside...
_SHOW_ALL = {
    *"frac dfrac tfrac cfrac binom sqrt mathbb mathfrak mathscr mathtt texttt textsf textnormal pmb rm bf it cal overset underset stackrel".split(),
    *"substack overbrace underbrace underline overrightarrow overleftarrow xrightarrow xleftarrow middle not begin end".split(),
    *"sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth ln log exp lim limsup liminf max min sup inf arg det dim ker deg".split(),
    *"gcd Pr mod bmod pmod iiint coprod bigcup bigcap bigoplus bigotimes bigvee bigwedge bigsqcup star bullet setminus odot ominus cong".split(),
    *"simeq asymp doteq prec succ preceq succeq supset supseteq sqcup sqcap uplus uparrow downarrow Uparrow Downarrow updownarrow".split(),
    *"Leftarrow longrightarrow longleftarrow Longrightarrow Longleftarrow Longleftrightarrow longmapsto hookrightarrow nearrow searrow".split(),
    *"swarrow nwarrow rightleftharpoons leadsto gets aleph Re Im imath jmath wp angle triangle square Box Diamond models vdash dashv".split(),
    *"top bot because therefore lbrace rbrace lbrack rbrack lvert rvert colon ddots dotsb dotsc lesssim gtrsim leqslant geqslant".split(),
    *"varrho varsigma varpi mathop mathrel mathbin mathord space aligned biggl biggr Biggl Biggr bigm lt gt land lnot flat sharp".split(),
}
_COMMAND = re.compile(r"\\([A-Za-z]+)")
_SIGN = re.compile(r"\\([^A-Za-z])")
_HARMLESS_SIGNS = frozenset("\\{},;: |%$#&_\n")
# `f\!\left(`: a bracket goes further on than `\!` goes back; anywhere else, several put a word over another.
_BEFORE_A_BRACKET = re.compile(r"\\!(?=\s*(?:\\left\s*)?[(\[])")
_BLOCK_WORD = re.compile(r"\\(?:begin|end)(?![A-Za-z])")
_COMMENT = re.compile(r"(?<!\\)(?:\\\\)*%")
_BLOCK = re.compile(r"\\(?:begin|end)\s*\{([^{}]*)\}")
_BLOCKS = re.compile(r"(?:equation|align|aligned|gather|gathered|eqnarray|split|cases|array|[pbvBV]?matrix|smallmatrix)\*?")
_COLUMNS = re.compile(r"\\begin\s*\{array\}(?!\s*\{[\slcr|]*\})")
_SHORT_TAG = re.compile(r"\\tag\*?\s*\{\s*\w{1,4}\s*\}")
_WIDEST_READ = 600  # letters of a line: a page makes a wider picture so small that nobody reads it
_DEEPEST = 40
_LONGEST = 5000

def escaped(text: str) -> str:
    """Words as Markdown writes them, whatever they hold."""
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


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


def hides_words(latex: str) -> bool:
    """Whether its drawing may leave out some of what it says, or show it where, or as, nobody reads it: it does with a command,
    or a block, that is not known to show everything."""
    if _COMMENT.search(latex) or _COLUMNS.search(latex) or any(len(line) > _WIDEST_READ for line in latex.split(r"\\")):
        return True
    if not set(_SIGN.findall(_BEFORE_A_BRACKET.sub("", latex))) <= _HARMLESS_SIGNS:
        return True
    blocks = _BLOCK.findall(latex)
    if len(blocks) != len(_BLOCK_WORD.findall(latex)) or not all(_BLOCKS.fullmatch(name.strip()) for name in blocks):
        return True
    commands = set(_COMMAND.findall(_SHORT_TAG.sub("", latex, count=1))) - {"notag"}
    shown = _NAMES.keys() | _BARE | _ACCENTS.keys() | (_AROUND - {"phantom"}) | _SHOW_ALL
    return not commands <= shown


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
