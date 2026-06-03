#!/usr/bin/env python3

import json
import sys
import os
import re

import ollama
import yaml
import jsonschema

# Use the client instance for session-consistent prefix caching
client = ollama.Client()

KNOWLEDGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge")
MODEL = "gemma4:e2b"

# Ollama options applied to every chat call
OLLAMA_OPTIONS = {
    "num_predict": 512,   # YAML configs are short; cap output tokens
    "num_ctx":     8192,  # system prompt alone is ~3.6K tokens; 4096 truncated the knowledge
    "temperature": 0.1,   # deterministic output, slightly faster
    "num_thread":  12,    # tune for your i7-1260P (try 8-16)
}


def load_knowledge():
    """Load all knowledge base files into memory."""
    files = {}
    required_files = ("schema.json", "examples.yaml", "docs.md")
    for name in required_files:
        path = os.path.join(KNOWLEDGE_DIR, name)
        if not os.path.exists(path):
            raise FileNotFoundError(f"Required knowledge file missing: {path}")
        with open(path, "r", encoding="utf-8") as f:
            files[name] = f.read()
    return files


def build_system_prompt(knowledge):
    """
    Build the system prompt.
    IMPORTANT: This string must be EXACTLY the same across calls to
    trigger Ollama's prefix caching.
    """
    return f"""You are a DistroRun configuration generator. You generate ONLY valid YAML
configuration files for the DistroRun custom Linux OS builder.

Your output must be a valid DistroRun YAML file and NOTHING else.
Do not include markdown fences, explanations, or commentary.
Output raw YAML only.

Below is the JSON Schema that defines every valid key, type, and constraint:

<SCHEMA>
{knowledge["schema.json"]}
</SCHEMA>

Below is the documentation describing each field and the rules:

<DOCUMENTATION>
{knowledge["docs.md"]}
</DOCUMENTATION>

Below are example configurations showing valid output:

<EXAMPLES>
{knowledge["examples.yaml"]}
</EXAMPLES>

CRITICAL RULES:
1. Output ONLY raw YAML. No markdown, no fences, no explanations.
2. Always include ALL required fields: version, name, distro, users.
3. For Fedora, ALWAYS include distro.type (either "server" or "workstation").
4. For Alpine, NEVER include distro.type.
5. Each user MUST have both "name" and "password".
6. At least one user is required.
7. Only use keys defined in the schema. No extra properties.
8. Use realistic package names from the target distro's repos.
9. version must be a quoted string like "1" or "1.0".
10. password MUST ALWAYS be like that mypass123. NEVER leave it quoted like "mypass123".
"""


def extract_yaml(text):
    """Extract YAML content from LLM response, stripping any markdown fences."""
    text = re.sub(r"^```(?:ya?ml)?\s*\n", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n```\s*$", "", text, flags=re.MULTILINE)
    text = text.strip()
    text = re.sub(r"^---\s*\n", "", text)
    text = re.sub(r"\n---\s*$", "", text)
    return text.strip()


def coerce_passwords(parsed):
    """Ensure all user passwords are strings (LLMs often emit unquoted numbers)."""
    if not isinstance(parsed, dict):
        return parsed
    for user in parsed.get("users", []):
        if isinstance(user, dict) and "password" in user:
            user["password"] = str(user["password"])
    if "version" in parsed:
        parsed["version"] = str(parsed["version"])
    return parsed


def validate_yaml(yaml_str, schema):
    """Parse YAML and validate against JSON schema. Returns (parsed, errors)."""
    try:
        parsed = yaml.safe_load(yaml_str)
    except yaml.YAMLError as e:
        return None, [f"YAML parse error: {e}"]

    if not isinstance(parsed, dict):
        return None, ["Output is not a YAML mapping"]

    parsed = coerce_passwords(parsed)

    errors = []
    try:
        jsonschema.validate(instance=parsed, schema=schema)
    except jsonschema.ValidationError as e:
        path = ".".join(str(p) for p in e.absolute_path)
        msg = f"Schema validation: {e.message} (at {path})" if path else f"Schema validation: {e.message}"
        errors.append(msg)

    return parsed, errors


def warmup(system_prompt):
    """
    Pre-warm the model so the first real request isn't slow.
    Generates just 1 token to load weights and cache the system prompt.
    """
    print("\033[90m  Warming up model...\033[0m", end="", flush=True)
    try:
        client.chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": "hi"},
            ],
            think=False,
            options={**OLLAMA_OPTIONS, "num_predict": 1},
        )
        print("\033[90m done.\033[0m\n")
    except Exception as e:
        print(f"\n\033[33m  Warmup failed (continuing anyway): {e}\033[0m\n")


def generate(prompt, system_prompt, schema):
    """Generate a DistroRun YAML config from a natural language prompt."""
    print(f"\n\033[0m Prompt: \033[1m{prompt}\033[0m")
    print(f"\033[90m  Generating...\033[0m\n")

    chunks = []
    try:
        stream = client.chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": prompt},
            ],
            think=False,   # gemma4:e2b is a thinking model — without this it emits empty content
            options=OLLAMA_OPTIONS,
            stream=True,   # stream tokens as they arrive
        )
        for chunk in stream:
            token = chunk["message"]["content"]
            print(token, end="", flush=True)
            chunks.append(token)
        print()  # newline after streamed output

    except Exception as e:
        print(f"\033[31m✗ Ollama error:\033[0m {e}")
        print(f"\033[90m  Make sure Ollama is running (ollama serve) and {MODEL} is pulled.\033[0m")
        return None

    raw = "".join(chunks)
    yaml_str = extract_yaml(raw)
    parsed, errors = validate_yaml(yaml_str, schema)

    if errors:
        print("\n\033[33m Validation issues:\033[0m")
        for err in errors:
            print(f"  \033[33m•\033[0m {err}")
        print(f"\n\033[90m--- Raw output ---\033[0m")
        print(yaml_str)
        print(f"\033[90m--- End ---\033[0m\n")
        return yaml_str
    else:
        print(f"\n\033[32m✓ Valid DistroRun YAML generated!\033[0m\n")
        return yaml_str


BANNER = """
\033[36m╔══════════════════════════════════════════════╗
║         DistroRun RAG Generator              ║
║   Generate YAML configs for you              ║
╚══════════════════════════════════════════════╝\033[0m
"""


def main():
    print(BANNER)

    # Load knowledge base
    try:
        knowledge = load_knowledge()
    except FileNotFoundError as e:
        print(f"\033[31m✗ Missing knowledge file:\033[0m {e}")
        sys.exit(1)

    schema = json.loads(knowledge["schema.json"])
    system_prompt = build_system_prompt(knowledge)
    print(f"\033[0m System prompt: {len(system_prompt):,} chars")

    # Pre-warm the model to load weights + cache the system prompt
    warmup(system_prompt)

    # Single-shot mode (argument passed on command line)
    if len(sys.argv) > 1:
        prompt = " ".join(sys.argv[1:])
        generate(prompt, system_prompt, schema)
        return

    # Interactive mode
    print("Type a description of the Linux OS you want to build.")
    print("Examples:")
    print('  \033[90m"Alpine server with nginx, curl, and two users"\033[0m')
    print('  \033[90m"Fedora workstation with GNOME and Firefox"\033[0m')
    print('  \033[90m"Minimal Fedora server with just SSH"\033[0m')
    print()
    print("Type \033[1mquit\033[0m or \033[1mexit\033[0m to stop.\n")

    while True:
        try:
            prompt = input("\033[36mdistrorun-rag ▸\033[0m ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n\033[90mGoodbye!\033[0m")
            break

        if not prompt:
            continue
        if prompt.lower() in ("quit", "exit", "q"):
            print("\033[90mGoodbye!\033[0m")
            break

        result = generate(prompt, system_prompt, schema)

        # Offer to save
        if result:
            try:
                save = input("\033[90mSave to file? (enter filename or press Enter to skip): \033[0m").strip()
                if save:
                    if not save.endswith(".yaml") and not save.endswith(".yml"):
                        save += ".distrorun.yaml"
                    with open(save, "w") as f:
                        f.write(result + "\n")
                    print(f"\033[32m✓\033[0m Saved to \033[1m{save}\033[0m\n")
            except (KeyboardInterrupt, EOFError):
                print()


if __name__ == "__main__":
    main()
