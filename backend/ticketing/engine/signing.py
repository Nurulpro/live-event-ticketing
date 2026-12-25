import hashlib
import hmac


def sign(secret: str, timestamp: str, raw_body: bytes) -> str:
    return hmac.new(secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256).hexdigest()


def is_valid(secret: str, timestamp: str, raw_body: bytes, signature: str) -> bool:
    return hmac.compare_digest(sign(secret, timestamp, raw_body).encode(), signature.encode())
