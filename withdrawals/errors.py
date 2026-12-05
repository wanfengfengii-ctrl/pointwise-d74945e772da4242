class WithdrawalNotFound(LookupError):
    pass


class WithdrawalParameterMismatch(ValueError):
    pass


class WithdrawalClosed(ValueError):
    """A fresh edit, freeze, order or sample touches a draft under withdrawal."""
