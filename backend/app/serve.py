import asyncio
import sys

import uvicorn


def loop_factory() -> asyncio.AbstractEventLoop:
    # Psycopg's asynchronous connections require a selector loop on Windows.
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()


if __name__ == "__main__":
    uvicorn.run("app.main:create_app", factory=True, workers=1, loop="app.serve:loop_factory")
