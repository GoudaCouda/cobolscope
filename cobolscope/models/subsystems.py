"""
cobolscope.models.subsystems
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Canonical Pydantic v2 models for mainframe data subsystems:
- DB2 embedded SQL (DCLGEN table declarations, cursors, host-variable bindings)
- Adabas direct calls (Control Block FNR/CMD/RSP, Format/Record/Search/Value Buffers)
- Uniform DataStoreAccess / DataStoreFieldBinding interface across subsystems.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from .base import SourceLocation


class Db2ColumnSpec(BaseModel):
    """Column specification extracted from EXEC SQL DECLARE ... TABLE (DCLGEN)."""
    model_config = ConfigDict(populate_by_name=True)

    name: str
    sql_type: str
    length: Optional[int] = None
    scale: Optional[int] = None
    byte_length: Optional[int] = None
    nullable: bool = True


class Db2TableDeclaration(BaseModel):
    """DB2 table schema declaration from EXEC SQL DECLARE ... TABLE."""
    model_config = ConfigDict(populate_by_name=True)

    schema_name: Optional[str] = None
    table_name: str
    qualified_name: str
    columns: List[Db2ColumnSpec] = Field(default_factory=list)
    source_member: Optional[str] = None
    location: Optional[SourceLocation] = None


class Db2CursorDeclaration(BaseModel):
    """DB2 cursor definition parsed from EXEC SQL DECLARE <CURSOR> CURSOR FOR ..."""
    model_config = ConfigDict(populate_by_name=True)

    cursor_name: str
    tables: List[str] = Field(default_factory=list)
    selected_columns: List[str] = Field(default_factory=list)
    table_aliases: Dict[str, str] = Field(default_factory=dict)
    raw_sql: str = ""
    location: Optional[SourceLocation] = None


class DataStoreFieldBinding(BaseModel):
    """Uniform column/field-to-DataField binding across DB2 and Adabas subsystems."""
    model_config = ConfigDict(populate_by_name=True)

    store_field: str
    cobol_field_id: Optional[str] = None
    cobol_field_name: str = ""
    direction: Literal["STORE_TO_COBOL", "COBOL_TO_STORE", "FILTER"] = "STORE_TO_COBOL"
    role: str = ""
    store_type_spec: Optional[str] = None
    cobol_pic: Optional[str] = None
    cobol_byte_length: Optional[int] = None
    store_byte_length: Optional[int] = None
    relative_offset: Optional[int] = None
    match_kind: str = "EXACT_OFFSET_MATCH"
    indicator_field_id: Optional[str] = None
    indicator_field_name: Optional[str] = None
    length_mismatch: bool = False


class Db2SqlAccess(BaseModel):
    """Structured DB2 SQL access extracted from a COBOL Program."""
    model_config = ConfigDict(populate_by_name=True)

    program_id: str
    paragraph_name: Optional[str] = None
    operation: str
    tables: List[str] = Field(default_factory=list)
    cursor_name: Optional[str] = None
    columns_referenced: List[str] = Field(default_factory=list)
    host_bindings: List[DataStoreFieldBinding] = Field(default_factory=list)
    raw_sql: str = ""
    location: Optional[SourceLocation] = None


class AdabasCallAccess(BaseModel):
    """Structured Adabas direct call extracted from CALL 'ADABAS' ... USING CB, FB, RB [, SB, VB, IB]."""
    model_config = ConfigDict(populate_by_name=True)

    program_id: str
    paragraph_name: Optional[str] = None
    call_target: str = "ADABAS"
    command_code: Optional[str] = None
    operation: str = "UNKNOWN"
    file_number: Optional[int] = None
    control_block_field_id: Optional[str] = None
    format_buffer_text: Optional[str] = None
    record_buffer_field_id: Optional[str] = None
    search_buffer_text: Optional[str] = None
    value_buffer_field_id: Optional[str] = None
    response_code_field_id: Optional[str] = None
    field_bindings: List[DataStoreFieldBinding] = Field(default_factory=list)
    location: Optional[SourceLocation] = None


class DataStoreAccess(BaseModel):
    """Uniform datastore read/write/filter access across DB2 and Adabas subsystems."""
    model_config = ConfigDict(populate_by_name=True)

    store_type: Literal["DB2", "ADABAS"]
    store_name: str
    store_key: str
    operation: str
    program_id: str
    paragraph_name: Optional[str] = None
    cursor_name: Optional[str] = None
    command_code: Optional[str] = None
    field_bindings: List[DataStoreFieldBinding] = Field(default_factory=list)
    location: Optional[SourceLocation] = None
