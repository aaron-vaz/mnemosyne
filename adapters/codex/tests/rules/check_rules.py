"""Evaluates a generated .rules file independently of the generator (ast-parsed Starlark subset)."""
import ast
import shlex

KEYWORDS = {"pattern", "decision", "justification", "match", "not_match"}
STRICTNESS = {"allow": 1, "prompt": 2, "forbidden": 3}


def load(text):
    rules = []
    for node in ast.parse(text).body:
        call = node.value if isinstance(node, ast.Expr) else None
        if not (isinstance(call, ast.Call) and getattr(call.func, "id", None) == "prefix_rule" and not call.args):
            raise ValueError(f"line {node.lineno}: only keyword prefix_rule(...) calls are allowed")
        rule = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
        if set(rule) != KEYWORDS or rule["decision"] not in STRICTNESS or not rule["pattern"]:
            raise ValueError(f"line {node.lineno}: bad rule")
        rules.append(rule)
    return rules


def matches(rule, tokens):
    pattern = rule["pattern"]
    if len(tokens) < len(pattern):
        return False
    return all(token in (e if isinstance(e, list) else [e]) for e, token in zip(pattern, tokens))


def segments(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    result = [[]]
    for token in lexer:
        if token and set(token) <= set("&|;"):
            result.append([])
        else:
            result[-1].append(token)
    return [segment for segment in result if segment]


def decide(rules, command):
    found = [r["decision"] for s in segments(command) for r in rules if matches(r, s)]
    return max(found, key=STRICTNESS.get, default="none")
