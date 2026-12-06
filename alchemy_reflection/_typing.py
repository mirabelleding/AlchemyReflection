from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

import numpy as np
import pandas as pd
import polars as pl
from sqlalchemy.types import TypeEngine

SQLDtype = TypeEngine | type[TypeEngine]
SQLCasts = Mapping[str, SQLDtype]
SQLParameters = Mapping[str, Any] | Sequence[Mapping[str, Any]]

PandasDtype = str | type | np.dtype | pd.api.extensions.ExtensionDtype
PandasDtypeArg = PandasDtype | Mapping[str, PandasDtype]
PandasDtypeBackend = Literal["numpy_nullable", "pyarrow"]
PandasParseDates = list[str] | dict[str, str] | dict[str, dict[str, Any]]

PolarsDtype = pl.DataType | type[pl.DataType]
PolarsSchemaOverrides = Mapping[str, PolarsDtype]