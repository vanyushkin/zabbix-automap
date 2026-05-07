"""Type stubs for zabbix_utils.exceptions."""

class APIRequestError(Exception):
    """Raised when the Zabbix API returns an error response."""

class ProcessingError(Exception):
    """Raised when the API request can't be sent or response can't be parsed."""

class APINotSupported(Exception):
    """Raised when an API version doesn't support the requested operation."""
