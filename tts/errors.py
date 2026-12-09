"""TTS xatolari: qaysi xatoni qayta urinish mumkin, qaysi biri provayderni o'chiradi."""


class TTSError(Exception):
    """Asosiy xato. retryable=True bo'lsa — shu provayderga qayta urinish mumkin."""
    retryable = False
    counts_as_failure = True   # circuit breaker'ga "xato" sifatida yoziladimi


class TransientError(TTSError):
    """Vaqtinchalik xato: tarmoq, timeout, 5xx."""
    retryable = True


class RateLimitError(TransientError):
    """429: provayder sekinroq so'ramoqda. Breaker'ni buzmaydi, faqat tezlikni pasaytiradi."""
    counts_as_failure = False

    def __init__(self, msg: str = "rate limit", retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


class QuotaExceededError(TTSError):
    """Limit/balans tugagan. Qayta urinilmaydi, boshqa kalitga O'TILMAYDI — boshqa provayderga fallback."""
    def __init__(self, msg: str = "quota exceeded", retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


class AuthError(TTSError):
    """Kalit noto'g'ri/ruxsat yo'q. Sozlama o'zgarmaguncha provayder uzoq vaqt o'chiriladi."""


class InvalidRequestError(TTSError):
    """Matn/parametr rad etildi (400/422). Provayder aybi emas."""
    counts_as_failure = False


class UnsupportedError(TTSError):
    """Provayder bu til/ovozni qo'llamaydi."""
    counts_as_failure = False


class ProviderUnavailable(TTSError):
    """Provayder o'chirilgan, sozlanmagan yoki breaker ochiq."""
    counts_as_failure = False


class AllProvidersFailed(TTSError):
    def __init__(self, attempts: list[str]):
        super().__init__("; ".join(attempts) or "hech bir provayder ishlamadi")
        self.attempts = attempts
