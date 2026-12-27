"""The review half of the fake claude: test_review.py appends it to fake_claude.py, which keeps the canary half.

PLAN maps a pass name to {"mode": ok, exit, unparsable, sleep or refused, "findings": [...]}.
"""

PLAN: dict = {}


def review(prompt: str, model: str) -> int:
    name = re.search(r'You are the "([^"]+)" pass', prompt)[1]
    marker = re.search(r"^BEGIN-([0-9a-f]+)$", prompt, re.M)[1]
    inputs = re.search(r"^Inputs: (.+)$", prompt, re.M)[1]
    step = PLAN.get(name, {})
    mode = step.get("mode", "ok")

    if mode == "sleep":
        # its own session, so that only the sandbox going down ends it
        subprocess.Popen([sys.executable, "-I", "-c", BEAT, "beat"], start_new_session=True)
        time.sleep(120)

    send({"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": name}]})
    if mode == "refused":
        send({"model": model}, "/v1/files")

    with open(os.path.join(inputs, "index.json")) as source:
        index = json.load(source)
    examined = []
    for entry in index:
        for part in entry["diff_files"]:
            with open(os.path.join(inputs, part), "rb") as diff:
                diff.read()
        if entry["reviewable"]:
            examined.append(entry["path"])

    answer = {"findings": step.get("findings", []), "files_examined": examined}
    if name == "main":
        answer.update(verdict="ready", confidence=90, briefing="The change edits the application.")
    text = f"Done.\nBEGIN-{marker}\n{json.dumps(answer)}\nEND-{marker}\n"
    if mode == "unparsable":
        text = "I found nothing."
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text,
                      "total_cost_usd": 0.25, "permission_denials": []}))
    return 3 if mode == "exit" else 0


if __name__ == "__main__":
    asked = sys.argv[sys.argv.index("-p") + 1]
    chosen = sys.argv[sys.argv.index("--model") + 1]
    sys.exit(canary(asked, chosen) if asked.startswith(CANARY_PROMPT_START) else review(asked, chosen))
