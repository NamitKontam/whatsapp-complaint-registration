def normalize_admin_email(email: str) -> str:
    """Return the canonical email representation used for admin accounts."""
    return email.strip().lower()
