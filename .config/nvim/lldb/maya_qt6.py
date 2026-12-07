# ==============================================================================
# This script provides LLDB formatters to enable nvim-dap-ui to present values
# without the need for expanding deep internal memory structures.
# ==============================================================================

import math
import os
import struct

import lldb

# ==============================================================================
# HELPERS
# ==============================================================================


def _eval_maya_expr(valobj, expr):
    """Safely evaluates a Maya C++ expression with a 250ms timeout."""
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    options = lldb.SBExpressionOptions()
    options.SetIgnoreBreakpoints(True)
    options.SetFetchDynamicValue(lldb.eDynamicCanRunTarget)
    options.SetTimeoutInMicroSeconds(250000)  # 250ms safety timeout
    res = non_ref.EvaluateExpression(expr, options)
    if res.IsValid() and res.GetError().Success():
        return res
    return None


def _eval_maya_string(valobj, expr):
    """Safely evaluates a Maya method returning const char* or bool."""
    res = _eval_maya_expr(valobj, expr)
    if res:
        summary = res.GetSummary()
        if summary:
            return summary
        val = res.GetValue()
        if val:
            return val
    return None


# ==============================================================================
# FILTERED C++ EXCEPTION BREAKPOINT
# ==============================================================================


def _get_plugin_module_name(debugger):
    """Reads the plugin module name passed from Neovim via LLDB settings or env."""
    # Check LLDB user-defined setting set by initCommands
    res = lldb.SBCommandReturnObject()
    debugger.GetCommandInterpreter().HandleCommand("settings show target.env-vars", res)
    if res.Succeeded():
        for line in res.GetOutput().splitlines():
            if "MAYA_PLUGIN_MODULE=" in line:
                return line.split("=", 1)[1].strip().strip('"')
    return os.environ.get("MAYA_PLUGIN_MODULE", "")


def _on_cxx_throw(frame, bp_loc, internal_dict):
    """Pauses on __cxa_throw ONLY if triggered by your plugin's binary."""
    thread = frame.GetThread()
    debugger = thread.GetProcess().GetTarget().GetDebugger()
    plugin_name = _get_plugin_module_name(debugger)
    if not plugin_name:
        return False

    # Walk the top few frames to skip __cxa_throw / std::throw_* wrappers
    for i in range(1, min(thread.GetNumFrames(), 6)):
        caller_frame = thread.GetFrameAtIndex(i)
        mod_name = caller_frame.GetModule().GetFileSpec().GetFilename() or ""
        if plugin_name in mod_name:
            return True
    return False


# ==============================================================================
# QT 6 FORMATTERS (ZERO-CALL MEMORY READERS)
#
# Because Qt 6 libraries in Maya are stripped release binaries, these functions
# read d.ptr, d.size, etc. from memory rather than calling Qt functions.
# ==============================================================================


def qstring_summary(valobj, internal_dict):
    """Extracts UTF-16 characters directly from Qt 6's QArrayDataPointer."""
    d = valobj.GetChildMemberWithName("d")
    ptr = d.GetChildMemberWithName("ptr").GetValueAsUnsigned(0)
    size = d.GetChildMemberWithName("size").GetValueAsUnsigned(0)
    if ptr == 0 or size == 0:
        return '""'
    err = lldb.SBError()
    read_len = min(size, 512) * 2
    raw = valobj.GetProcess().ReadMemory(ptr, read_len, err)
    if not err.Success():
        return "<invalid QString>"
    text = raw.decode("utf-16-le", errors="replace")
    return f'"{text}..."' if size > 512 else f'"{text}"'


def qbytearray_summary(valobj, internal_dict):
    """Safely reads QByteArray without relying on null-termination."""
    d = valobj.GetChildMemberWithName("d")
    ptr = d.GetChildMemberWithName("ptr").GetValueAsUnsigned(0)
    size = d.GetChildMemberWithName("size").GetValueAsUnsigned(0)
    if ptr == 0 or size == 0:
        return '"" (size=0)'
    err = lldb.SBError()
    read_len = min(size, 512)
    raw = valobj.GetProcess().ReadMemory(ptr, read_len, err)
    if not err.Success():
        return "<invalid QByteArray>"
    suffix = "..." if size > 512 else ""
    try:
        text = raw.decode("utf-8")
        if text.isprintable():
            return f'"{text}{suffix}" (size={size})'
    except UnicodeDecodeError:
        pass
    hex_preview = " ".join(f"{b:02x}" for b in raw[:16])
    more = " ..." if size > 16 else ""
    return f"[{hex_preview}{more}] (size={size})"


def qlist_summary(valobj, internal_dict):
    """Displays the element count for Qt 6 QList / QVector / QStringList."""
    d = valobj.GetChildMemberWithName("d")
    size = d.GetChildMemberWithName("size").GetValueAsSigned(-1)
    if size < 0:
        return "size=<unknown>"
    return f"size={size}"


def qvariant_summary(valobj, internal_dict):
    """Reads Qt 6 QVariant::Private inline payload and QMetaType ID."""
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    d = non_ref.GetChildMemberWithName("d")
    packed_type = d.GetChildMemberWithName("packedType").GetValueAsUnsigned(0)
    if packed_type == 0:
        return "QVariant(Invalid)"

    # In Qt 6, QMetaTypeInterface* is stored in packedType (aligned to 8 bytes)
    iface_addr = packed_type & ~0x7
    if iface_addr == 0:
        return "QVariant(Invalid)"

    err = lldb.SBError()
    proc = non_ref.GetProcess()
    # QMetaTypeInterface layout: revision(2), alignment(2), size(4), flags(4), typeId(4), name(const char*)
    type_id_bytes = proc.ReadMemory(iface_addr + 12, 4, err)
    name_ptr_bytes = proc.ReadMemory(iface_addr + 16, 8, err)
    if not err.Success():
        return "<invalid QVariant>"

    type_id = struct.unpack("<I", type_id_bytes)[0]
    name_ptr = struct.unpack("<Q", name_ptr_bytes)[0]
    type_name = proc.ReadCStringFromMemory(name_ptr, 64, err) or f"typeId={type_id}"

    data = d.GetChildMemberWithName("data")
    # Common Qt 6 QMetaType::Type IDs stored inline in QVariant::Private::Data
    if type_id == 1:  # Bool
        val = bool(data.GetChildMemberWithName("b").GetValueAsUnsigned(0))
        return f"QVariant(bool, {val})"
    elif type_id == 2:  # Int
        val = data.GetChildMemberWithName("i").GetValueAsSigned(0)
        return f"QVariant(int, {val})"
    elif type_id == 3:  # UInt
        val = data.GetChildMemberWithName("u").GetValueAsUnsigned(0)
        return f"QVariant(uint, {val})"
    elif type_id == 4:  # LongLong
        val = data.GetChildMemberWithName("ll").GetValueAsSigned(0)
        return f"QVariant(qlonglong, {val})"
    elif type_id == 6:  # Double
        val = data.GetChildMemberWithName("d").GetValue()
        return f"QVariant(double, {val})"
    elif type_id == 38:  # Float
        val = data.GetChildMemberWithName("f").GetValue()
        return f"QVariant(float, {val})"
    elif type_id == 10:  # QString (stored inline in Data::data[24] in Qt 6)
        target = non_ref.GetTarget()
        qstr_type = target.FindFirstType("QString")
        if qstr_type.IsValid():
            qstr_val = data.CreateValueFromData("str", data.GetData(), qstr_type)
            return f"QVariant(QString, {qstring_summary(qstr_val, internal_dict)})"

    return f"QVariant({type_name})"


def qversionnumber_summary(valobj, internal_dict):
    """Extracts version segments directly from Qt 6 QVersionNumber::SegmentStorage."""
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    addr = non_ref.GetLoadAddress()
    if addr == lldb.LLDB_INVALID_ADDRESS:
        return "<invalid QVersionNumber>"

    err = lldb.SBError()
    raw_storage = non_ref.GetProcess().ReadMemory(addr, 8, err)
    if not err.Success() or len(raw_storage) < 8:
        return "<invalid QVersionNumber>"

    raw_u64 = struct.unpack("<Q", raw_storage)[0]
    is_inline = (raw_u64 & 1) == 1

    if is_inline:
        count = (raw_storage[0] >> 1) & 0x7F
        if count == 0:
            return '""'
        segments = [str(raw_storage[i]) for i in range(1, min(count + 1, 8))]
        return f'"{".".join(segments)}"'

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


def mstring_summary(valobj, internal_dict):
    res = _eval_maya_string(valobj, "asChar()")
    return res if res else "<uninitialized MString>"


def mstatus_summary(valobj, internal_dict):
    """Displays MS::kSuccess or the human-readable MStatus error string."""
    code_res = _eval_maya_expr(valobj, "(int)statusCode()")
    if code_res:
        code = code_res.GetValueAsSigned(-1)
        if code == 0:
            return "MS::kSuccess"
        err_str = _eval_maya_string(valobj, "errorString().asChar()")
        if err_str:
            return f"Error ({code}): {err_str}"
    return "<MStatus>"


def mobject_summary(valobj, internal_dict):
    """Displays whether MObject is null and its MFn::Type name (e.g., kMesh)."""
    is_null = _eval_maya_string(valobj, "isNull()")
    if is_null == "true":
        return "kNullObj"
    api_type = _eval_maya_string(valobj, "apiTypeStr()")
    return api_type.strip('"') if api_type else ""


def mdagpath_summary(valobj, internal_dict):
    """Displays the full DAG path (e.g., |pCube1|pCubeShape1)."""
    path = _eval_maya_string(valobj, "fullPathName().asChar()")
    return path if path else ""


def mplug_summary(valobj, internal_dict):
    """Displays the node.attribute name (e.g., pCube1.translateX)."""
    name = _eval_maya_string(valobj, "name().asChar()")
    return name if name else ""


def mmatrix_summary(valobj, internal_dict):
    """Shows translation components (row 3) in the compact summary line."""
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    mat = non_ref.GetChildMemberWithName("matrix")
    row3 = mat.GetChildAtIndex(3)
    if row3 and row3.IsValid():
        tx = row3.GetChildAtIndex(0).GetValue()
        ty = row3.GetChildAtIndex(1).GetValue()
        tz = row3.GetChildAtIndex(2).GetValue()
        return f"T=({tx}, {ty}, {tz})"
    return ""


class MMatrixSyntheticProvider:
    """Expands MMatrix / MFloatMatrix into 4 formatted row strings."""

    def __init__(self, valobj, internal_dict):
        self.valobj = valobj
        self.rows = []

    def update(self):
        self.rows = []
        mat = self.valobj.GetChildMemberWithName("matrix")
        if not mat or not mat.IsValid():
            return
        target = self.valobj.GetTarget()
        char_ptr_type = target.GetBasicType(lldb.eBasicTypeChar).GetPointerType()
        for r in range(4):
            row = mat.GetChildAtIndex(r)
            if row and row.IsValid():
                vals = [
                    f"{float(row.GetChildAtIndex(c).GetValue() or 0.0):8.4f}"
                    for c in range(4)
                ]
                row_text = f"[{', '.join(vals)}]"
                self.rows.append((f"[Row {r}]", row_text, char_ptr_type))

    def num_children(self):
        return len(self.rows)

    def get_child_index(self, name):
        for i, (label, _, _) in enumerate(self.rows):
            if label == name:
                return i
        return -1

    def get_child_at_index(self, index):
        if 0 <= index < len(self.rows):
            label, text, char_ptr_type = self.rows[index]
            data = lldb.SBData.CreateDataFromCString(
                self.valobj.GetProcess().GetByteOrder(),
                self.valobj.GetProcess().GetAddressByteSize(),
                text,
            )
            return self.valobj.CreateValueFromData(label, data, char_ptr_type)
        return None

    def has_children(self):
        return len(self.rows) > 0


def maya_array_summary(valobj, internal_dict):
    """Displays length=N for Maya SDK array types and MSelectionList."""
    res = _eval_maya_expr(valobj, "length()")
    if res:
        return f"length={res.GetValueAsUnsigned(0)}"
    return "length=<unknown>"


class MayaArraySyntheticProvider:
    """Expands MPointArray, MVectorArray, MIntArray, MDoubleArray, MObjectArray."""

    def __init__(self, valobj, internal_dict):
        self.valobj = valobj
        self.length = 0

    def update(self):
        res = _eval_maya_expr(valobj, "length()")
        self.length = res.GetValueAsUnsigned(0) if res else 0

    def num_children(self):
        return min(self.length, 100)

    def get_child_index(self, name):
        try:
            return int(name.lstrip("[").rstrip("]"))
        except ValueError:
            return -1

    def get_child_at_index(self, index):
        if index < 0 or index >= self.num_children():
            return None
        elem = _eval_maya_expr(self.valobj, f"operator[]({index})")
        if elem and elem.IsValid():
            return elem.Clone(f"[{index}]")
        return None

    def has_children(self):
        return self.length > 0


class MSelectionListSyntheticProvider:
    """Expands MSelectionList items into their DAG paths or dependency node types."""

    def __init__(self, valobj, internal_dict):
        self.valobj = valobj
        self.length = 0

    def update(self):
        res = _eval_maya_expr(self.valobj, "length()")
        self.length = res.GetValueAsUnsigned(0) if res else 0

    def num_children(self):
        return min(self.length, 100)

    def get_child_index(self, name):
        try:
            return int(name.lstrip("[").rstrip("]"))
        except ValueError:
            return -1

    def get_child_at_index(self, index):
        if index < 0 or index >= self.num_children():
            return None
        expr = (
            f"({{ MDagPath _p; MObject _o; "
            f"getDagPath({index}, _p) == MS::kSuccess ? _p.fullPathName().asChar() : "
            f'(getDependNode({index}, _o) == MS::kSuccess ? _o.apiTypeStr() : ""); }})'
        )
        res = _eval_maya_expr(self.valobj, expr)
        if res and res.IsValid():
            return res.Clone(f"[{index}]")
        return None

    def has_children(self):
        return self.length > 0


# ==============================================================================
# MAYA SDK EXTENDED FORMATTERS (DATA HANDLES, MATH, UNITS, BOUNDS)
# ==============================================================================

_EULER_ORDERS = {
    0: "kXYZ",
    1: "kYZX",
    2: "kZXY",
    3: "kXZY",
    4: "kYXZ",
    5: "kZYX",
}

_MTIME_UNITS = {
    0: "kInvalid",
    1: "kHours",
    2: "kMinutes",
    3: "kSeconds",
    4: "kMilliseconds",
    5: "kGames 15fps",
    6: "kFilm 24fps",
    7: "kPAL 25fps",
    8: "kNTSC 30fps",
    9: "kShowScan 48fps",
    10: "kPALField 50fps",
    11: "kNTSCField 60fps",
    12: "k2fps",
    13: "k3fps",
    14: "k4fps",
    15: "k5fps",
    16: "k6fps",
    17: "k8fps",
    18: "k10fps",
    19: "k12fps",
    20: "k16fps",
    21: "k20fps",
    22: "k40fps",
    23: "k75fps",
    24: "k80fps",
    25: "k100fps",
    26: "k120fps",
    27: "k125fps",
    28: "k150fps",
    29: "k200fps",
    30: "k240fps",
    31: "k250fps",
    32: "k300fps",
    33: "k375fps",
    34: "k400fps",
    35: "k500fps",
    36: "k600fps",
    37: "k750fps",
    38: "k1200fps",
    39: "k1500fps",
    40: "k2000fps",
    41: "k3000fps",
    42: "k6000fps",
}


def mdatahandle_summary(valobj, internal_dict):
    """Inspects MDataHandle numeric or plugin data type and displays its value."""
    is_num_res = _eval_maya_expr(valobj, "isNumeric()")
    if is_num_res and is_num_res.GetValue() == "true":
        num_type_res = _eval_maya_expr(valobj, "(int)numericType()")
        ntype = num_type_res.GetValueAsSigned(-1) if num_type_res else -1
        # MFnNumericData::Type enum values
        if ntype == 1:  # kBoolean
            v = _eval_maya_expr(valobj, "asBool()")
            return f"bool: {v.GetValue() if v else '?'}"
        elif ntype in (2, 3, 4):  # kByte, kChar, kShort
            v = _eval_maya_expr(valobj, "(int)asShort()")
            return f"short: {v.GetValueAsSigned(0) if v else '?'}"
        elif ntype in (5, 6):  # k2Short, k3Short
            v = _eval_maya_expr(valobj, "asShort2()")
            return f"short2/3: {v.GetSummary() if v else '?'}"
        elif ntype in (7, 8):  # kLong / kInt
            v = _eval_maya_expr(valobj, "asInt()")
            return f"int: {v.GetValueAsSigned(0) if v else '?'}"
        elif ntype == 11:  # kFloat
            v = _eval_maya_expr(valobj, "asFloat()")
            return f"float: {float(v.GetValue() or 0.0):.6g}" if v else "float: ?"
        elif ntype in (12, 13):  # k2Float, k3Float
            expr = "asFloat3()" if ntype == 13 else "asFloat2()"
            v = _eval_maya_expr(valobj, expr)
            if v:
                x = float(v.GetChildAtIndex(0).GetValue() or 0.0)
                y = float(v.GetChildAtIndex(1).GetValue() or 0.0)
                if ntype == 13:
                    z = float(v.GetChildAtIndex(2).GetValue() or 0.0)
                    return f"float3: ({x:.4f}, {y:.4f}, {z:.4f})"
                return f"float2: ({x:.4f}, {y:.4f})"
        elif ntype == 14:  # kDouble
            v = _eval_maya_expr(valobj, "asDouble()")
            return f"double: {float(v.GetValue() or 0.0):.6g}" if v else "double: ?"
        elif ntype in (15, 16):  # k2Double, k3Double
            expr = "asDouble3()" if ntype == 16 else "asDouble2()"
            v = _eval_maya_expr(valobj, expr)
            if v:
                x = float(v.GetChildAtIndex(0).GetValue() or 0.0)
                y = float(v.GetChildAtIndex(1).GetValue() or 0.0)
                if ntype == 16:
                    z = float(v.GetChildAtIndex(2).GetValue() or 0.0)
                    return f"double3: ({x:.4f}, {y:.4f}, {z:.4f})"
                return f"double2: ({x:.4f}, {y:.4f})"
        elif ntype == 19:  # kAddr
            v = _eval_maya_expr(valobj, "asAddr()")
            return f"addr: {v.GetValue() if v else '?'}"

    # Non-numeric types (kString, kMatrix, kMesh, etc.)
    dtype_res = _eval_maya_expr(valobj, "(int)type()")
    dtype = dtype_res.GetValueAsSigned(-1) if dtype_res else -1
    if dtype == 4:  # MFnData::kString
        s = _eval_maya_string(valobj, "asString().asChar()")
        return f"string: {s}" if s else 'string: ""'
    elif dtype == 5:  # MFnData::kMatrix
        m = _eval_maya_expr(valobj, "asMatrix()")
        if m:
            return f"matrix: {mmatrix_summary(m, internal_dict)}"
    elif dtype == 0:  # MFnData::kInvalid
        return "<empty MDataHandle>"

    # Fallback: inspect underlying MObject apiTypeStr() if present
    api_type = _eval_maya_string(valobj, "data().apiTypeStr()")
    if api_type:
        return f"data: {api_type.strip('"')}"
    return f"<MDataHandle type={dtype}>"


def marraydatahandle_summary(valobj, internal_dict):
    """Displays element count and active logical index for MArrayDataHandle."""
    count_res = _eval_maya_expr(valobj, "elementCount()")
    idx_res = _eval_maya_expr(valobj, "elementIndex()")
    count = count_res.GetValueAsUnsigned(0) if count_res else 0
    if count == 0:
        return "elements=0"
    idx = idx_res.GetValueAsUnsigned(0) if idx_res else 0
    return f"elements={count}, currentIndex=[{idx}]"


class MArrayDataHandleSyntheticProvider:
    """Safely expands MArrayDataHandle elements using a stack copy so the live cursor isn't mutated."""

    def __init__(self, valobj, internal_dict):
        self.valobj = valobj
        self.count = 0

    def update(self):
        res = _eval_maya_expr(self.valobj, "elementCount()")
        self.count = res.GetValueAsUnsigned(0) if res else 0

    def num_children(self):
        # Cap at 100 elements to prevent UI stalls on dense mesh/weight arrays
        return min(self.count, 100)

    def get_child_index(self, name):
        # Labels look like "[0] (logical=2)" -> extract leading integer
        try:
            bracket_part = name.split("]", 1)[0]
            return int(bracket_part.lstrip("["))
        except (ValueError, IndexError):
            return -1

    def get_child_at_index(self, index):
        if index < 0 or index >= self.num_children():
            return None

        # Copy *this onto the stack, advance 'index' times via next(), and return inputValue()
        expr = (
            f"({{ MArrayDataHandle _c = *this; "
            f"for (unsigned int _i = 0; _i < {index}; ++_i) {{ _c.next(); }} "
            f"_c.inputValue(); }})"
        )
        handle_res = _eval_maya_expr(self.valobj, expr)
        if not handle_res or not handle_res.IsValid():
            return None

        # Fetch the logical Maya array index (handles sparse arrays like, [3], [7])
        logical_expr = (
            f"({{ MArrayDataHandle _c = *this; "
            f"for (unsigned int _i = 0; _i < {index}; ++_i) {{ _c.next(); }} "
            f"_c.elementIndex(); }})"
        )
        idx_res = _eval_maya_expr(self.valobj, logical_expr)
        logical_idx = idx_res.GetValueAsUnsigned(index) if idx_res else index

        label = (
            f"[{index}] (logical={logical_idx})"
            if logical_idx != index
            else f"[{index}]"
        )
        return handle_res.Clone(label)

    def has_children(self):
        return self.count > 0


def mquaternion_summary(valobj, internal_dict):
    """Displays (x, y, z, w) alongside equivalent XYZ Euler degrees."""
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    x = float(non_ref.GetChildMemberWithName("x").GetValue() or 0.0)
    y = float(non_ref.GetChildMemberWithName("y").GetValue() or 0.0)
    z = float(non_ref.GetChildMemberWithName("z").GetValue() or 0.0)
    w = float(non_ref.GetChildMemberWithName("w").GetValue() or 1.0)

    euler_res = _eval_maya_expr(valobj, "asEulerRotation()")
    if euler_res and euler_res.IsValid():
        ex = math.degrees(
            float(euler_res.GetChildMemberWithName("x").GetValue() or 0.0)
        )
        ey = math.degrees(
            float(euler_res.GetChildMemberWithName("y").GetValue() or 0.0)
        )
        ez = math.degrees(
            float(euler_res.GetChildMemberWithName("z").GetValue() or 0.0)
        )
        return f"({x:.3f}, {y:.3f}, {z:.3f}, {w:.3f}) | Euler=({ex:.1f}°, {ey:.1f}°, {ez:.1f}°)"
    return f"({x:.4f}, {y:.4f}, {z:.4f}, {w:.4f})"


def meulerrotation_summary(valobj, internal_dict):
    """Displays Euler angles in degrees and the rotation order (e.g. kXYZ)."""
    non_ref = valobj.GetNonSyntheticValue() if valobj.IsSynthetic() else valobj
    rx = math.degrees(float(non_ref.GetChildMemberWithName("x").GetValue() or 0.0))
    ry = math.degrees(float(non_ref.GetChildMemberWithName("y").GetValue() or 0.0))
    rz = math.degrees(float(non_ref.GetChildMemberWithName("z").GetValue() or 0.0))
    order_val = non_ref.GetChildMemberWithName("order").GetValueAsSigned(0)
    order_str = _EULER_ORDERS.get(order_val, f"order={order_val}")
    return f"({rx:.2f}°, {ry:.2f}°, {rz:.2f}°) [{order_str}]"


def mtransformationmatrix_summary(valobj, internal_dict):
    """Displays translation and Euler rotation degrees for MTransformationMatrix."""
    t_res = _eval_maya_expr(valobj, "getTranslation(MSpace::kTransform)")
    r_res = _eval_maya_expr(valobj, "eulerRotation()")
    parts = []
    if t_res and t_res.IsValid():
        tx = float(t_res.GetChildMemberWithName("x").GetValue() or 0.0)
        ty = float(t_res.GetChildMemberWithName("y").GetValue() or 0.0)
        tz = float(t_res.GetChildMemberWithName("z").GetValue() or 0.0)
        parts.append(f"T=({tx:.3f}, {ty:.3f}, {tz:.3f})")
    if r_res and r_res.IsValid():
        rx = math.degrees(float(r_res.GetChildMemberWithName("x").GetValue() or 0.0))
        ry = math.degrees(float(r_res.GetChildMemberWithName("y").GetValue() or 0.0))
        rz = math.degrees(float(r_res.GetChildMemberWithName("z").GetValue() or 0.0))
        parts.append(f"R=({rx:.1f}°, {ry:.1f}°, {rz:.1f}°)")
    return " | ".join(parts) if parts else "<MTransformationMatrix>"


def mtime_summary(valobj, internal_dict):
    """Displays frame/time value and its MTime::Unit rate label."""
    val_res = _eval_maya_expr(valobj, "value()")
    unit_res = _eval_maya_expr(valobj, "(int)unit()")
    if val_res:
        val = float(val_res.GetValue() or 0.0)
        unit_id = unit_res.GetValueAsSigned(0) if unit_res else 0
        unit_str = _MTIME_UNITS.get(unit_id, f"unit={unit_id}")
        return f"{val:.4g} [{unit_str}]"
    return "<MTime>"


def mangle_summary(valobj, internal_dict):
    """Displays MAngle in both radians and degrees."""
    rad_res = _eval_maya_expr(valobj, "asRadians()")
    if rad_res:
        rad = float(rad_res.GetValue() or 0.0)
        deg = math.degrees(rad)
        return f"{deg:.2f}° ({rad:.4f} rad)"
    return "<MAngle>"


def mdistance_summary(valobj, internal_dict):
    """Displays MDistance in centimeters (internal) and meters."""
    cm_res = _eval_maya_expr(valobj, "asCentimeters()")
    if cm_res:
        cm = float(cm_res.GetValue() or 0.0)
        return f"{cm:.4g} cm ({cm / 100.0:.4g} m)"
    return "<MDistance>"


def mboundingbox_summary(valobj, internal_dict):
    """Displays min and max corners of an MBoundingBox on one line."""
    min_res = _eval_maya_expr(valobj, "min()")
    max_res = _eval_maya_expr(valobj, "max()")
    if min_res and max_res and min_res.IsValid() and max_res.IsValid():
        min_x = float(min_res.GetChildMemberWithName("x").GetValue() or 0.0)
        min_y = float(min_res.GetChildMemberWithName("y").GetValue() or 0.0)
        min_z = float(min_res.GetChildMemberWithName("z").GetValue() or 0.0)
        max_x = float(max_res.GetChildMemberWithName("x").GetValue() or 0.0)
        max_y = float(max_res.GetChildMemberWithName("y").GetValue() or 0.0)
        max_z = float(max_res.GetChildMemberWithName("z").GetValue() or 0.0)
        return (
            f"min=({min_x:.3f}, {min_y:.3f}, {min_z:.3f}) "
            f"max=({max_x:.3f}, {max_y:.3f}, {max_z:.3f})"
        )
    return "<MBoundingBox>"


# ==============================================================================
# REGISTRATION
# ==============================================================================


def __lldb_init_module(debugger, internal_dict):
    cat = debugger.GetDefaultCategory()

    # Qt 6 summaries
    qt_summaries = {
        "QString": "maya_qt6.qstring_summary",
        "QByteArray": "maya_qt6.qbytearray_summary",
        "QVariant": "maya_qt6.qvariant_summary",
        "QVersionNumber": "maya_qt6.qversionnumber_summary",
    }

    for type_name, func_name in qt_summaries.items():
        cat.AddTypeSummary(
            lldb.SBTypeNameSpecifier(type_name, False),
            lldb.SBTypeSummary.CreateWithFunctionName(func_name),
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

    # Maya scalar & handle summaries
    maya_types = {
        "MString": "maya_qt6.mstring_summary",
        "MStatus": "maya_qt6.mstatus_summary",
        "MObject": "maya_qt6.mobject_summary",
        "MDagPath": "maya_qt6.mdagpath_summary",
        "MPlug": "maya_qt6.mplug_summary",
        "MDataHandle": "maya_qt6.mdatahandle_summary",
        "MArrayDataHandle": "maya_qt6.marraydatahandle_summary",
        "MQuaternion": "maya_qt6.mquaternion_summary",
        "MEulerRotation": "maya_qt6.meulerrotation_summary",
        "MTransformationMatrix": "maya_qt6.mtransformationmatrix_summary",
        "MTime": "maya_qt6.mtime_summary",
        "MAngle": "maya_qt6.mangle_summary",
        "MDistance": "maya_qt6.mdistance_summary",
        "MBoundingBox": "maya_qt6.mboundingbox_summary",
    }

    for type_name, func_name in maya_types.items():
        cat.AddTypeSummary(
            lldb.SBTypeNameSpecifier(type_name, False),
            lldb.SBTypeSummary.CreateWithFunctionName(func_name),
        )

    # Maya Matrices
    for mat_type in ["MMatrix", "MFloatMatrix"]:
        cat.AddTypeSummary(
            lldb.SBTypeNameSpecifier(mat_type, False),
            lldb.SBTypeSummary.CreateWithFunctionName("maya_qt6.mmatrix_summary"),
        )
        cat.AddTypeSynthetic(
            lldb.SBTypeNameSpecifier(mat_type, False),
            lldb.SBTypeSynthetic.CreateWithClassName(
                "maya_qt6.MMatrixSyntheticProvider"
            ),
        )

    # Maya Arrays
    maya_arrays = [
        "MPointArray",
        "MFloatPointArray",
        "MVectorArray",
        "MFloatVectorArray",
        "MIntArray",
        "MDoubleArray",
        "MFloatArray",
        "MObjectArray",
        "MStringArray",
        "MPlugArray",
        "MDagPathArray",
    ]

    for arr_type in maya_arrays:
        cat.AddTypeSummary(
            lldb.SBTypeNameSpecifier(arr_type, False),
            lldb.SBTypeSummary.CreateWithFunctionName("maya_qt6.maya_array_summary"),
        )
        cat.AddTypeSynthetic(
            lldb.SBTypeNameSpecifier(arr_type, False),
            lldb.SBTypeSynthetic.CreateWithClassName(
                "maya_qt6.MayaArraySyntheticProvider"
            ),
        )

    # Maya Selection List
    cat.AddTypeSummary(
        lldb.SBTypeNameSpecifier("MSelectionList", False),
        lldb.SBTypeSummary.CreateWithFunctionName("maya_qt6.maya_array_summary"),
    )
    cat.AddTypeSynthetic(
        lldb.SBTypeNameSpecifier("MSelectionList", False),
        lldb.SBTypeSynthetic.CreateWithClassName(
            "maya_qt6.MSelectionListSyntheticProvider"
        ),
    )

    # Maya Array Data Handle (expands elements safely via stack copy)
    cat.AddTypeSynthetic(
        lldb.SBTypeNameSpecifier("MArrayDataHandle", False),
        lldb.SBTypeSynthetic.CreateWithClassName(
            "maya_qt6.MArrayDataHandleSyntheticProvider"
        ),
    )
