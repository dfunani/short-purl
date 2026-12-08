from pydantic import BaseModel, HttpUrl


class URLShortenerRequest(BaseModel):
    url: HttpUrl
