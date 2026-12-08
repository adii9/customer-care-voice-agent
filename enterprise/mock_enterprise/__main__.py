import os

import uvicorn

from mock_enterprise.api import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8100")),
                log_level="warning")
