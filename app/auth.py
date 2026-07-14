import os

from fastapi import Header, HTTPException


API_KEY = os.environ.get("API_KEY")


async def verify_api_key(x_api_key:str | None = Header(default=None)):
    if API_KEY is None:
        return
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Missing or invalid API key")