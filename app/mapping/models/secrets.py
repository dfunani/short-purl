from pydantic import BaseModel


class Secrets(BaseModel):
    db_host: str
    db_name: str
    db_port: str
    db_username: str
    db_password: str
    token: str
    environment: str
