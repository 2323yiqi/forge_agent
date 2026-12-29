"""Local service for running the example regression suite without model credentials."""

import os
from pathlib import Path

import uvicorn
from console_demo import roles

from forge_agent import ModelPrice
from forge_agent.service import create_app

if __name__ == "__main__":
    if not (key := os.environ.get("FORGE_API_KEY")):
        raise SystemExit("请先设置 FORGE_API_KEY")
    agents = roles()
    app = create_app(
        Path(os.environ.get("FORGE_DATA_DIR", ".forge/evaluations")),
        {name: agents[name] for name in ("Researcher", "Analyst")},
        api_key=key,
        prices={("offline", "demo"): ModelPrice(input_per_million=5, output_per_million=15)},
        console_dir=os.environ.get("FORGE_CONSOLE_DIR"),
    )
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("FORGE_PORT", "8000")))
