# ==============================================================================
# This script provides LLDB formatters to enable nvim-dap-ui to present values
# without the need for expanding deep internal memory structures.
#
# Key Details in This Script
# * Zero-call Qt 6 memory reading. Because Qt 6 libraries in Maya are stripped
#   release binaries, qstring_summary and QListSyntheticProvider read d.ptr and
#   d.size directly from memory rather than calling Qt functions. Expanding a
#   QList<QString> in nvim-dap-ui automatically chains both formatters so you
#   see [0] = "item1", [1] = "item2".
# * Safe expression timeouts for Maya types. Maya SDK types (MObject, MDagPath,
#   MPlug) wrap opaque internal handles (MPtrBase), so the formatters call
#   apiTypeStr(), fullPathName(), and name() with a 250ms timeout and
#   breakpoint-ignore flags to prevent LLDB from hanging Maya's main thread.
# * UI freeze protection. Strings are capped at 512 characters and QList
#   children are capped at 100 items so inspecting large meshes or point arrays
#   doesn't stall Neovim.
# ==============================================================================

import lldb

# ==============================================================================
# QT 6 FORMATTERS
# ==============================================================================


def qstring_summary(valobj, internal_dict):
    """Extracts UTF-16 characters directly from Qt 6's QArrayDataPointer."""
    d = valobj.GetChildMemberWithName("d")
    ptr = d.GetChildMemberWithName("ptr").GetValueAsUnsigned(0)
    size = d.GetChildMemberWithName("size").GetValueAsUnsigned(0)
    if ptr == 0 or size == 0:
        return '""'
    err = lldb.SBError()
    # Cap read at 512 chars to avoid freezing the UI on huge strings
    read_len = min(size, 512) * 2
    raw = valobj.GetProcess().ReadMemory(ptr, read_len, err)
    if not err.Success():
        return "<invalid QString>"
    text = raw.decode("utf-16-le", errors="replace")
    return f'"{text}..."' if size > 512 else f'"{text}"'


def qlist_summary(valobj, internal_dict):
    """Displays the element count for Qt 6 QList / QVector / QStringList."""
    d = valobj.GetChildMemberWithName("d")
    size = d.GetChildMemberWithName("size").GetValueAsSigned(-1)
    if size < 0:
        return "size=<unknown>"
    return f"size={size}"


def qversionnumber_summary(valobj, internal_dict):
    """Extracts version segments directly from Qt 6 QVersionNumber::SegmentStorage."""
    # Unwrap const/reference qualifiers if present (e.g., const QVersionNumber)
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    addr = non_ref.GetLoadAddress()
    if addr == lldb.LLDB_INVALID_ADDRESS:
        return "<invalid QVersionNumber>"

    err = lldb.SBError()
    raw_storage = non_ref.GetProcess().ReadMemory(addr, 8, err)
    if not err.Success() or len(raw_storage) < 8:
        return "<invalid QVersionNumber>"

    import struct

    raw_u64 = struct.unpack("<Q", raw_storage)[0]
    is_inline = (raw_u64 & 1) == 1

    if is_inline:
        # On little-endian systems, byte 0 holds (size << 1) | 1, bytes 1..7 hold segments
        count = (raw_storage[0] >> 1) & 0x7F
        if count == 0:
            return '""'
        segments = [str(raw_storage[i]) for i in range(1, min(count + 1, 8))]
        return f'"{".".join(segments)}"'

    # Heap-allocated QList<int>* when segments > 7 or any segment > 255
    if raw_u64 == 0:
        return '""'
    m_segments = non_ref.GetChildMemberWithName("m_segments")
    list_obj = m_segments.GetChildMemberWithName("pointer_segments").Dereference()
    d = list_obj.GetChildMemberWithName("d")
    data_ptr = d.GetChildMemberWithName("ptr").GetValueAsUnsigned(0)
    size = d.GetChildMemberWithName("size").GetValueAsSigned(0)
    if data_ptr == 0 or size <= 0:
        return '""'

    count = min(size, 32)
    raw_heap = non_ref.GetProcess().ReadMemory(data_ptr, count * 4, err)
    if not err.Success():
        return "<invalid QVersionNumber>"

    segments = [str(v) for v in struct.unpack(f"<{count}i", raw_heap)]
    suffix = "..." if size > 32 else ""
    return f'"{".".join(segments)}{suffix}"'


class QListSyntheticProvider:
    """Allows expanding QList<T> / QVector<T> in nvim-dap-ui like a standard array."""

    def __init__(self, valobj, internal_dict):
        self.valobj = valobj
        self.ptr = None
        self.size = 0
        self.elem_type = None
        self.elem_size = 0

    def update(self):
        try:
            d = self.valobj.GetChildMemberWithName("d")
            self.size = d.GetChildMemberWithName("size").GetValueAsUnsigned(0)
            ptr_val = d.GetChildMemberWithName("ptr")
            self.ptr = ptr_val.GetValueAsUnsigned(0)

            # Resolve template argument T (or QString for QStringList)
            val_type = self.valobj.GetType().GetCanonicalType()
            if val_type.GetNumberOfTemplateArguments() > 0:
                self.elem_type = val_type.GetTemplateArgumentType(0)
            else:
                target = self.valobj.GetTarget()
                self.elem_type = target.FindFirstType("QString")

            if self.elem_type and self.elem_type.IsValid():
                self.elem_size = self.elem_type.GetByteSize()
        except Exception:
            self.size = 0

    def num_children(self):
        # Cap exposed elements at 100 so huge containers don't stall nvim-dap-ui
        return min(self.size, 100)

    def get_child_index(self, name):
        try:
            return int(name.lstrip("[").rstrip("]"))
        except ValueError:
            return -1

    def get_child_at_index(self, index):
        if (
            index < 0
            or index >= self.num_children()
            or not self.ptr
            or not self.elem_type
        ):
            return None
        offset = index * self.elem_size
        return self.valobj.CreateValueFromAddress(
            f"[{index}]", self.ptr + offset, self.elem_type
        )

    def has_children(self):
        return self.size > 0


# ==============================================================================
# MAYA SDK FORMATTERS
# ==============================================================================


def _eval_maya_string(valobj, expr):
    """Safely evaluates a Maya method returning const char* or MString."""
    options = lldb.SBExpressionOptions()
    options.SetIgnoreBreakpoints(True)
    options.SetFetchDynamicValue(lldb.eDynamicCanRunTarget)
    options.SetTimeoutInMicroSeconds(250000)  # 250ms safety timeout
    res = valobj.EvaluateExpression(expr, options)
    if res.IsValid() and res.GetError().Success():
        summary = res.GetSummary()
        if summary:
            return summary
    return None


def mstring_summary(valobj, internal_dict):
    res = _eval_maya_string(valobj, "asChar()")
    return res if res else "<uninitialized MString>"


def mobject_summary(valobj, internal_dict):
    """Displays whether MObject is null and its MFn::Type name (e.g., kMesh)."""
    is_null = _eval_maya_string(valobj, "isNull()")
    if is_null == "true":
        return "kNullObj"
    api_type = _eval_maya_string(valobj, "apiTypeStr()")
    return api_type.strip('"') if api_type else "<MObject>"


def mdagpath_summary(valobj, internal_dict):
    """Displays the full DAG path (e.g., |pCube1|pCubeShape1)."""
    path = _eval_maya_string(valobj, "fullPathName().asChar()")
    return path if path else "<invalid MDagPath>"


def mplug_summary(valobj, internal_dict):
    """Displays the node.attribute name (e.g., pCube1.translateX)."""
    name = _eval_maya_string(valobj, "name().asChar()")
    return name if name else "<null MPlug>"


# ==============================================================================
# REGISTRATION
# ==============================================================================


def __lldb_init_module(debugger, internal_dict):
    cat = debugger.GetDefaultCategory()

    # Qt 6 summaries
    cat.AddTypeSummary(
        lldb.SBTypeNameSpecifier("QString", False),
        lldb.SBTypeSummary.CreateWithFunctionName("maya_qt6.qstring_summary"),
    )
    cat.AddTypeSummary(
        lldb.SBTypeNameSpecifier("QVersionNumber", False),
        lldb.SBTypeSummary.CreateWithFunctionName("maya_qt6.qversionnumber_summary"),
    )
    for qt_list in ["^QList<.*>$", "^QVector<.*>$", "QStringList"]:
        is_regex = qt_list.startswith("^")
        cat.AddTypeSummary(
            lldb.SBTypeNameSpecifier(qt_list, is_regex),
            lldb.SBTypeSummary.CreateWithFunctionName("maya_qt6.qlist_summary"),
        )
        cat.AddTypeSynthetic(
            lldb.SBTypeNameSpecifier(qt_list, is_regex),
            lldb.SBTypeSynthetic.CreateWithClassName("maya_qt6.QListSyntheticProvider"),
        )

    # Maya summaries
    maya_types = {
        "MString": "maya_qt6.mstring_summary",
        "MObject": "maya_qt6.mobject_summary",
        "MDagPath": "maya_qt6.mdagpath_summary",
        "MPlug": "maya_qt6.mplug_summary",
    }
    for type_name, func_name in maya_types.items():
        cat.AddTypeSummary(
            lldb.SBTypeNameSpecifier(type_name, False),
            lldb.SBTypeSummary.CreateWithFunctionName(func_name),
        )
