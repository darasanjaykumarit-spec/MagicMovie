import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    """Application configuration supporting local dev mode and AWS production mode."""

    BASE_DIR = os.path.abspath(os.path.dirname(__file__))
    DATA_DIR = os.path.join(BASE_DIR, "data")

    SECRET_KEY = os.environ.get("SECRET_KEY", "movie-magic-dev-secret-key-change-me")
    STORAGE_MODE = os.environ.get("STORAGE_MODE", "local").strip().lower()

    # AWS settings (IAM Role provides credentials automatically on EC2)
    AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
    DYNAMODB_USERS_TABLE = os.environ.get("DYNAMODB_USERS_TABLE", "MovieMagic_Users")
    DYNAMODB_MOVIES_TABLE = os.environ.get("DYNAMODB_MOVIES_TABLE", "MovieMagic_Movies")
    DYNAMODB_BOOKINGS_TABLE = os.environ.get("DYNAMODB_BOOKINGS_TABLE", "MovieMagic_Bookings")
    SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

    CONVENIENCE_FEE_PER_TICKET = 25  # INR / flat fee unit
    TAX_RATE = 0.18
    ADMIN_EMAILS = {
        e.strip().lower()
        for e in os.environ.get("ADMIN_EMAILS", "admin@moviemagic.in").split(",")
        if e.strip()
    }
