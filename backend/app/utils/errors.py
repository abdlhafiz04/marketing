"""Custom errors used in the whole project."""


class DataError(Exception):
    """A problem with the user's data or file.

    The message is written for the user, so it is safe to show on the page.
    """
