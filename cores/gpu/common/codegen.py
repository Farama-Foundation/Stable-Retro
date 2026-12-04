"""Source-independent tooling for explicit-context emulator generators."""

import re

FUNCTION = re.compile(
    r"^(?P<return>(?:(?:static|inline)\s+)*[\w\s*]+?)"
    r"(?P<name>\w+)\s*\((?P<args>.*?)\)\s*\{",
    re.S,
)


def chunks(text):
    start = depth = 0
    quote = None
    escaped = False
    for i, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and FUNCTION.match(text[start : i + 1].strip()):
                yield text[start : i + 1].strip()
                start = i + 1
        elif char == ";" and depth == 0:
            item = text[start : i + 1].strip()
            if item and item != ";":
                yield item
            start = i + 1
    if text[start:].strip():
        raise ValueError("Unparsed source tail: " + text[start : start + 100])


def extract_function(text, name):
    match = re.search(rf"^[\w *]+\b{name}\([^;]*?\)\s*\{{", text, re.M)
    if match is None:
        raise ValueError(name)
    end = match.end()
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[match.start() : end]


def strip_arg_name(arg):
    arg = arg.strip()
    if arg == "void" or not arg:
        return ""
    match = re.search(r"(\w+)\s*(?:\[[^\]]*\])?$", arg)
    if match and match.group(1) not in {
        "void",
        "int",
        "char",
        "short",
        "long",
        "float",
        "double",
        "unsigned",
        "signed",
    }:
        candidate = arg[: match.start()].strip()
        if candidate:
            return candidate + ("*" if "[" in arg[match.start() :] else "")
    return arg


def callbacks(text):
    pattern = re.compile(
        r"(?P<ret>(?:(?:unsigned|signed|const)\s+)*(?:\w+)(?:\s*\*)?)\s*"
        r"\(\s*\*\s*(?:const\s+)?(?P<name>\w+)\s*(?P<array>\[[^\]]*\])?\s*\)"
        r"\s*\((?P<args>[^()]*)\)",
    )

    def replace(match):
        args = [strip_arg_name(arg) for arg in match["args"].split(",")]
        args = [arg for arg in args if arg]
        return (
            "Bound<"
            + ", ".join([match["ret"]] + args)
            + "> "
            + match["name"]
            + (match["array"] or "")
        )

    while pattern.search(text):
        text = pattern.sub(replace, text)
    return text


def global_name(item):
    item = item.rstrip(";").split("=", 1)[0].strip()
    if "}" in item:
        item = item.rsplit("}", 1)[1]
    match = re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*$", item)
    return match.group(1) if match else None


def split_commas(text):
    depth = 0
    start = 0
    for i, char in enumerate(text):
        if char in "(<[":
            depth += 1
        elif char in ")>]":
            depth -= 1
        elif char == "," and depth == 0:
            yield text[start:i]
            start = i + 1
    yield text[start:]


def declarations(text):
    text = text.rstrip(";").strip()
    if "{" in text:
        end = text.rfind("}") + 1
        base, names = text[:end], text[end:]
    else:
        first = next(split_commas(text))
        name = global_name(first)
        if not name:
            raise ValueError("Unrecognized snapshot declaration: " + text)
        position = re.search(
            rf"\b{re.escape(name)}\b\s*(?:\[[^\]]*\]\s*)*$",
            first,
        ).start()
        base, names = text[:position], text[position:]
    for declaration in split_commas(names):
        name = global_name(declaration)
        if not name:
            raise ValueError("Unrecognized snapshot field: " + declaration)
        yield base.strip(), name, len(re.findall(r"\[[^\]]*\]", declaration))


def snapshot_helpers(types, members, constants, bindings, *, union_members=None):
    union_members = {} if union_members is None else union_members
    aliases = {}
    for declaration in types:
        if declaration.startswith("typedef "):
            for base, name, dimensions in declarations(
                declaration.removeprefix("typedef "),
            ):
                aliases[name] = (base, dimensions)
    names = []
    for member in members:
        for _, name, _ in declarations(re.sub(r"^alignas\(\d+\)\s*", "", member)):
            names.append(name)
    statements = []
    counter = 0

    def visit(base, path, dimensions=0, seen=()):
        nonlocal counter
        if base in aliases:
            if base in seen:
                raise ValueError("Recursive inline snapshot type: " + base)
            target, extra_dimensions = aliases[base]
            return visit(target, path, dimensions + extra_dimensions, (*seen, base))
        if dimensions:
            counter += 1
            element = f"element{counter}"
            nested = visit(base, element, dimensions - 1, seen)
            return [f"for(auto& {element}: {path}) {{", *nested, "}"] if nested else []
        if base.startswith("Bound<"):
            return [f"codec.bound({path});"]
        if base.startswith("enum "):
            return []
        if "*" in base and "{" not in base:
            return [f"codec.pointer({path});"]
        if "{" in base:
            body = base[base.index("{") + 1 : base.rfind("}")]
            result = []
            for declaration in chunks(body):
                for child, name, dims in declarations(declaration):
                    if (
                        base.startswith("union")
                        and path in union_members
                        and name != union_members[path]
                    ):
                        continue
                    result.extend(visit(child, path + "." + name, dims, seen))
            return result
        if not re.fullmatch(
            r"(?:const\s+)?(?:unsigned|signed|int|long|short|char|float|double|UINT\d+|INT\d+|\s)+",
            base,
        ):
            raise ValueError("Snapshot type is not classified: " + base)
        return []

    for declaration in members:
        declaration = re.sub(r"^alignas\(\d+\)\s*", "", declaration)
        for base, name, dims in declarations(declaration):
            statements.extend(visit(base, "value." + name, dims))
    tables = [global_name(item.removeprefix("MACHINE_TABLE ")) for item in constants]
    return (
        "\nstruct SnapshotField { const char* name; size_t offset; size_t size; };\n"
        "static const SnapshotField snapshot_fields[] = {\n"
        + "\n".join(
            f'{{"{name}",offsetof(Machine,{name}),sizeof(((Machine*)0)->{name})}},'
            for name in names
        )
        + "\n};\n"
        "template<class Codec> MACHINE_HD void visit_snapshot_pointers(Machine& value,Codec& codec) {\n"
        + "\n".join(statements)
        + "\n}\n"
        "MACHINE_HD const void* snapshot_table(unsigned id,size_t& size) { switch(id) {\n"
        + "\n".join(
            f"case {i}:size=sizeof({name});return &{name};"
            for i, name in enumerate(tables)
        )
        + "\ndefault:size=0;return nullptr;}}\n"
        f"static constexpr unsigned snapshot_table_count={len(tables)};\n"
        "template<class Callback,class Method> MACHINE_HD unsigned callback_match(Callback,Method,unsigned) {return 0;}\n"
        "template<class Method> MACHINE_HD unsigned callback_match(Method a,Method b,unsigned id) {return a==b?id:0;}\n"
        "template<class Callback,class Method> MACHINE_HD bool callback_assign(Callback&,Method) {return false;}\n"
        "template<class Method> MACHINE_HD bool callback_assign(Method& a,Method b) {a=b;return true;}\n"
        "template<class R,class... A> MACHINE_HD unsigned encode_callback(Bound<R,A...>& value) {\n"
        "if(!value)return 0;unsigned id=0;\n"
        + "\n".join(
            f"id=callback_match(value.function,&Machine::{name},{i + 1});if(id)return id;"
            for i, name in enumerate(sorted(bindings))
        )
        + "\nreturn ~0U;}\n"
        "template<class R,class... A> MACHINE_HD bool decode_callback(Bound<R,A...>& value,unsigned id,Machine* owner) {\n"
        "value.owner=owner;switch(id) {case 0:value={};return true;\n"
        + "\n".join(
            f"case {i + 1}:return callback_assign(value.function,&Machine::{name});"
            for i, name in enumerate(sorted(bindings))
        )
        + "\ndefault:return false;}}\n"
    )
