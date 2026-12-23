"""'Any' for type hints, without the module 'typing'.

Loading 'typing' would make every start of the server slower, and only type checkers
such as mypy need it. They treat TYPE_CHECKING as true, whatever its value is.
"""

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any
else:
    Any = object
