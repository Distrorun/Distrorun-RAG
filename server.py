#!/usr/bin/env python3
"""FastAPI server wrapping the DistroRun RAG generator."""

import json
import asyncio
from datetime import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

import ollama

from generate import (
    load_knowledge,
    build_system_prompt,
    extract_yaml,
    validate_yaml,
    MODEL,
    OLLAMA_OPTIONS,
)

# --- Globals loaded at startup ---
knowledge = None
system_prompt = None
schema = None


def log(message: str):
    """Print a message to the CLI with a dimmed timestamp."""
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"\033[90m[{timestamp}]\033[0m {message}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global knowledge, system_prompt, schema
    knowledge = load_knowledge()
    schema = json.loads(knowledge["schema.json"])
    system_prompt = build_system_prompt(knowledge)
    log(f"RAG server ready — system prompt: {len(system_prompt):,} chars, model: {MODEL}")
    yield


app = FastAPI(title="DistroRun RAG API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Request models ---
class GenerateRequest(BaseModel):
    prompt: str


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    prompt: str
    history: list[ChatMessage] = []


# --- Endpoints ---
@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL}


@app.post("/generate")
async def generate_endpoint(req: GenerateRequest):
    """Generate a DistroRun YAML config (non-streaming)."""
    log(f"POST /generate - Prompt: {req.prompt[:50]}{'...' if len(req.prompt) > 50 else ''}")
    try:
        response = ollama.chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": req.prompt},
            ],
            think=False,
            options=OLLAMA_OPTIONS,
        )
    except Exception as e:
        return JSONResponse(
            status_code=502,
            content={"error": f"Ollama error: {e}. Make sure Ollama is running and {MODEL} is pulled."},
        )

    raw = response["message"]["content"]
    yaml_str = extract_yaml(raw)
    parsed, errors = validate_yaml(yaml_str, schema)

    if errors:
        log(f"POST /generate - Generated with {len(errors)} validation errors")
    else:
        log("POST /generate - Successfully generated valid YAML")

    return {
        "yaml": yaml_str,
        "valid": len(errors) == 0,
        "errors": errors,
    }


@app.post("/chat")
async def chat_endpoint(req: ChatRequest):
    """Stream a DistroRun YAML config generation with conversation history."""
    log(f"POST /chat - Starting stream for prompt: {req.prompt[:50]}{'...' if len(req.prompt) > 50 else ''}")

    async def event_generator():
        try:
            # Build messages list
            messages = [{"role": "system", "content": system_prompt}]
            for msg in req.history:
                messages.append({"role": msg.role, "content": msg.content})
            messages.append({"role": "user", "content": req.prompt})

            # Stream from Ollama
            full_content = ""
            stream = ollama.chat(
                model=MODEL,
                messages=messages,
                think=False,
                options=OLLAMA_OPTIONS,
                stream=True,
            )

            for chunk in stream:
                token = chunk["message"]["content"]
                full_content += token
                yield {"data": json.dumps({"type": "token", "content": token})}
                await asyncio.sleep(0)  # Yield control to event loop

            # After streaming, validate the result
            yaml_str = extract_yaml(full_content)
            parsed, errors = validate_yaml(yaml_str, schema)

            yield {
                "data": json.dumps({
                    "type": "result",
                    "yaml": yaml_str,
                    "valid": len(errors) == 0,
                    "errors": errors,
                })
            }

            log("POST /chat - Stream complete")
            yield {"data": "[DONE]"}

        except Exception as e:
            log(f"POST /chat - Error: {e}")
            yield {
                "data": json.dumps({
                    "type": "error",
                    "content": f"Error: {e}. Make sure Ollama is running and {MODEL} is pulled.",
                })
            }

    return EventSourceResponse(event_generator())


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8080, reload=True)
