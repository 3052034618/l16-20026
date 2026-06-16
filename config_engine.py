import re
import string
from typing import Any, Dict, List, Optional, Tuple, Union
from collections import OrderedDict


class ConfigError(Exception):
    pass


class DuplicateKeyError(ConfigError):
    pass


class ParseError(ConfigError):
    pass


SECTION_HEADER_RE = re.compile(r'^\s*\[\s*([^\]]+?)\s*\]\s*(?:[;#].*)?$')
KEY_VALUE_RE = re.compile(r'^\s*([A-Za-z_][\w.-]*)\s*=\s*(.+?)\s*$')
COMMENT_RE = re.compile(r'^\s*[;#]')
BLANK_RE = re.compile(r'^\s*$')
ARRAY_RE = re.compile(r'^\[(.*)\]\s*$', re.DOTALL)
INLINE_TABLE_RE = re.compile(r'^\{(.*)\}\s*$', re.DOTALL)
STRING_SINGLE_RE = re.compile(r"^'([^']*)'\s*$")
STRING_DOUBLE_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*$')
BARE_KEY_RE = re.compile(r'^[A-Za-z_][\w-]*$')

TRUE_VALUES = {'true', 'yes', 'on'}
FALSE_VALUES = {'false', 'no', 'off'}


class ConfigNode:
    def __init__(self):
        self._sections: 'OrderedDict[str, ConfigNode]' = OrderedDict()
        self._keys: 'OrderedDict[str, Any]' = OrderedDict()
        self._comments: Dict[str, str] = {}
        self._inline_comments: Dict[str, str] = {}
        self._section_comment: str = ''
        self._order: List[Tuple[str, str]] = []

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._keys:
            return self._keys[key]
        return default

    def set(self, key: str, value: Any, comment: str = '', inline_comment: str = ''):
        if key not in self._keys:
            self._order.append(('key', key))
        self._keys[key] = value
        if comment:
            self._comments[key] = comment
        if inline_comment:
            self._inline_comments[key] = inline_comment

    def section(self, name: str) -> 'ConfigNode':
        if name not in self._sections:
            self._order.append(('section', name))
            self._sections[name] = ConfigNode()
        return self._sections[name]

    def has_section(self, name: str) -> bool:
        return name in self._sections

    def has_key(self, key: str) -> bool:
        return key in self._keys

    def sections(self) -> List[str]:
        return list(self._sections.keys())

    def keys(self) -> List[str]:
        return list(self._keys.keys())

    def items(self):
        return self._keys.items()

    def section_items(self):
        return self._sections.items()

    def __getitem__(self, key: str) -> Any:
        if key in self._keys:
            return self._keys[key]
        if key in self._sections:
            return self._sections[key]
        raise KeyError(key)

    def __setitem__(self, key: str, value: Any):
        self.set(key, value)

    def __contains__(self, key: str) -> bool:
        return key in self._keys or key in self._sections

    def __repr__(self) -> str:
        return f'ConfigNode(keys={list(self._keys.keys())}, sections={list(self._sections.keys())})'


class ConfigParser:
    def __init__(self, duplicate_key_strategy: str = 'error',
                 duplicate_section_strategy: str = 'merge',
                 preserve_comments: bool = True):
        self.duplicate_key_strategy = duplicate_key_strategy
        self.duplicate_section_strategy = duplicate_section_strategy
        self.preserve_comments = preserve_comments
        self.root = ConfigNode()

    def parse(self, text: str) -> ConfigNode:
        self.root = ConfigNode()
        lines = text.split('\n')
        current = self.root
        current_section_path: List[str] = []
        pending_comments: List[str] = []
        multiline_key: Optional[str] = None
        multiline_value_parts: List[str] = []
        multiline_inline_comment: str = ''
        multiline_comment: str = ''
        bracket_depth = 0
        brace_depth = 0

        line_no = 0
        while line_no < len(lines):
            line_no += 1
            raw_line = lines[line_no - 1]
            line = raw_line.rstrip('\r')

            if multiline_key is not None:
                stripped_line = line.strip()
                multiline_value_parts.append(stripped_line)

                for ch in stripped_line:
                    if ch == '[':
                        bracket_depth += 1
                    elif ch == ']':
                        bracket_depth -= 1
                    elif ch == '{':
                        brace_depth += 1
                    elif ch == '}':
                        brace_depth -= 1

                if bracket_depth <= 0 and brace_depth <= 0:
                    full_value = '\n'.join(multiline_value_parts)
                    try:
                        value = self._parse_value(full_value)
                    except ValueError as e:
                        raise ParseError(f'Line {line_no}: Cannot parse value: {e}') from e

                    if current.has_key(multiline_key):
                        self._handle_duplicate_key(current, multiline_key, value, line_no)
                    else:
                        current.set(multiline_key, value, comment=multiline_comment,
                                    inline_comment=multiline_inline_comment)
                        if multiline_comment:
                            current._comments[multiline_key] = multiline_comment
                        if multiline_inline_comment:
                            current._inline_comments[multiline_key] = multiline_inline_comment

                    multiline_key = None
                    multiline_value_parts = []
                    multiline_inline_comment = ''
                    multiline_comment = ''
                    bracket_depth = 0
                    brace_depth = 0
                continue

            if BLANK_RE.match(line):
                pending_comments = []
                continue

            if COMMENT_RE.match(line):
                if self.preserve_comments:
                    comment_text = line.lstrip()[1:].strip()
                    pending_comments.append(comment_text)
                continue

            section_match = SECTION_HEADER_RE.match(line)
            if section_match:
                section_path_str = section_match.group(1).strip()
                section_path = self._parse_section_path(section_path_str)
                current = self._get_or_create_section(section_path, line_no)
                current_section_path = section_path
                if pending_comments:
                    current._section_comment = '\n'.join(pending_comments)
                    pending_comments = []
                continue

            kv_match = KEY_VALUE_RE.match(line)
            if kv_match:
                key = kv_match.group(1)
                value_part = kv_match.group(2)

                inline_comment = ''
                if self.preserve_comments:
                    value_part, inline_comment = self._extract_inline_comment(value_part)

                value_stripped = value_part.strip()
                bracket_depth = self._count_open_brackets(value_stripped, '[', ']')
                brace_depth = self._count_open_brackets(value_stripped, '{', '}')

                if bracket_depth > 0 or brace_depth > 0:
                    multiline_key = key
                    multiline_value_parts = [value_stripped]
                    multiline_inline_comment = inline_comment
                    multiline_comment = '\n'.join(pending_comments) if pending_comments else ''
                    pending_comments = []
                    continue

                try:
                    value = self._parse_value(value_stripped)
                except ValueError as e:
                    raise ParseError(f'Line {line_no}: Cannot parse value: {e}') from e

                comment_text = ''
                if pending_comments:
                    comment_text = '\n'.join(pending_comments)
                    pending_comments = []

                if current.has_key(key):
                    self._handle_duplicate_key(current, key, value, line_no)
                else:
                    current.set(key, value, comment=comment_text, inline_comment=inline_comment)
                    if comment_text:
                        current._comments[key] = comment_text
                    if inline_comment:
                        current._inline_comments[key] = inline_comment
                continue

            raise ParseError(f'Line {line_no}: Syntax error: {line!r}')

        if multiline_key is not None:
            raise ParseError('Unterminated multiline value')

        return self.root

    def _count_open_brackets(self, s: str, open_ch: str, close_ch: str) -> int:
        depth = 0
        in_single = False
        in_double = False
        in_escape = False

        for ch in s:
            if in_escape:
                in_escape = False
                continue
            if in_single:
                if ch == "'":
                    in_single = False
            elif in_double:
                if ch == '\\':
                    in_escape = True
                elif ch == '"':
                    in_double = False
            else:
                if ch == "'":
                    in_single = True
                elif ch == '"':
                    in_double = True
                elif ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1

        return max(0, depth)

    def _parse_section_path(self, path_str: str) -> List[str]:
        parts = []
        current = ''
        in_quote = None
        i = 0
        while i < len(path_str):
            ch = path_str[i]
            if in_quote:
                if ch == '\\' and i + 1 < len(path_str):
                    current += path_str[i + 1]
                    i += 2
                    continue
                if ch == in_quote:
                    in_quote = None
                    i += 1
                    continue
                current += ch
            else:
                if ch in ('"', "'"):
                    in_quote = ch
                elif ch == '.':
                    parts.append(current)
                    current = ''
                else:
                    current += ch
            i += 1
        if current:
            parts.append(current)
        if not parts:
            raise ValueError('Empty section path')
        return parts

    def _get_or_create_section(self, path: List[str], line_no: int) -> ConfigNode:
        node = self.root
        path_len = len(path)
        for i, part in enumerate(path):
            is_last = (i == path_len - 1)
            if not node.has_section(part):
                node.section(part)
            else:
                if is_last and self.duplicate_section_strategy == 'error':
                    full_path = '.'.join(path)
                    raise ConfigError(f'Line {line_no}: Duplicate section [{full_path}]')
            node = node.section(part)
        return node

    def _handle_duplicate_key(self, node: ConfigNode, key: str, value: Any, line_no: int):
        strategy = self.duplicate_key_strategy
        if strategy == 'error':
            raise DuplicateKeyError(f'Line {line_no}: Duplicate key "{key}"')
        elif strategy == 'overwrite':
            node._keys[key] = value
        elif strategy == 'merge' and isinstance(value, list) and isinstance(node._keys[key], list):
            node._keys[key].extend(value)
        elif strategy == 'merge':
            raise ConfigError(f'Line {line_no}: Cannot merge non-list values for key "{key}"')
        else:
            raise ConfigError(f'Unknown duplicate key strategy: {strategy}')

    def _extract_inline_comment(self, value_str: str) -> Tuple[str, str]:
        in_single = False
        in_double = False
        in_bracket = 0
        in_brace = 0

        for i, ch in enumerate(value_str):
            if in_single:
                if ch == "'":
                    in_single = False
            elif in_double:
                if ch == '\\' and i + 1 < len(value_str):
                    continue
                if ch == '"':
                    in_double = False
            elif in_bracket > 0:
                if ch == '[':
                    in_bracket += 1
                elif ch == ']':
                    in_bracket -= 1
            elif in_brace > 0:
                if ch == '{':
                    in_brace += 1
                elif ch == '}':
                    in_brace -= 1
            else:
                if ch == "'":
                    in_single = True
                elif ch == '"':
                    in_double = True
                elif ch == '[':
                    in_bracket += 1
                elif ch == '{':
                    in_brace += 1
                elif ch in ('#', ';'):
                    return value_str[:i].strip(), value_str[i + 1:].strip()

        return value_str.strip(), ''

    def _parse_value(self, value_str: str) -> Any:
        if not value_str:
            return ''

        stripped = value_str.strip()

        if ARRAY_RE.match(stripped):
            return self._parse_array(stripped)

        if INLINE_TABLE_RE.match(stripped):
            return self._parse_inline_table(stripped)

        if STRING_SINGLE_RE.match(stripped):
            return STRING_SINGLE_RE.match(stripped).group(1)

        if STRING_DOUBLE_RE.match(stripped):
            return self._unescape_string(STRING_DOUBLE_RE.match(stripped).group(1))

        lower = stripped.lower()
        if lower in TRUE_VALUES:
            return True
        if lower in FALSE_VALUES:
            return False

        try:
            if '.' in stripped or 'e' in lower:
                return float(stripped)
            return int(stripped)
        except ValueError:
            pass

        return stripped

    def _parse_array(self, array_str: str) -> List[Any]:
        match = ARRAY_RE.match(array_str)
        if not match:
            raise ValueError('Invalid array')
        inner = match.group(1).strip()
        if not inner:
            return []

        items = []
        current = ''
        in_single = False
        in_double = False
        bracket_depth = 0
        brace_depth = 0

        for ch in inner:
            if in_single:
                if ch == "'":
                    in_single = False
                current += ch
            elif in_double:
                if ch == '\\':
                    current += ch
                    continue
                if ch == '"':
                    in_double = False
                current += ch
            elif bracket_depth > 0:
                if ch == '[':
                    bracket_depth += 1
                elif ch == ']':
                    bracket_depth -= 1
                current += ch
            elif brace_depth > 0:
                if ch == '{':
                    brace_depth += 1
                elif ch == '}':
                    brace_depth -= 1
                current += ch
            else:
                if ch == "'":
                    in_single = True
                    current += ch
                elif ch == '"':
                    in_double = True
                    current += ch
                elif ch == '[':
                    bracket_depth += 1
                    current += ch
                elif ch == '{':
                    brace_depth += 1
                    current += ch
                elif ch == ',':
                    items.append(current.strip())
                    current = ''
                else:
                    current += ch

        if current.strip():
            items.append(current.strip())

        return [self._parse_value(item) for item in items]

    def _parse_inline_table(self, table_str: str) -> Dict[str, Any]:
        match = INLINE_TABLE_RE.match(table_str)
        if not match:
            raise ValueError('Invalid inline table')
        inner = match.group(1).strip()
        if not inner:
            return {}

        result = OrderedDict()
        current_key = ''
        current_value = ''
        state = 'key'
        in_single = False
        in_double = False
        bracket_depth = 0
        brace_depth = 0
        key_has_quotes = False
        key_quote_char = None

        def process_key(k: str, has_quotes: bool, quote_char: Optional[str]) -> str:
            k = k.strip()
            if has_quotes and quote_char and len(k) >= 2 and k[0] == quote_char and k[-1] == quote_char:
                inner = k[1:-1]
                if quote_char == '"':
                    return self._unescape_string(inner)
                return inner
            return k

        for ch in inner:
            if state == 'key':
                if in_single:
                    if ch == "'":
                        in_single = False
                    current_key += ch
                elif in_double:
                    if ch == '\\':
                        current_key += ch
                        continue
                    if ch == '"':
                        in_double = False
                    current_key += ch
                else:
                    if ch == "'":
                        in_single = True
                        key_has_quotes = True
                        key_quote_char = "'"
                        current_key += ch
                    elif ch == '"':
                        in_double = True
                        key_has_quotes = True
                        key_quote_char = '"'
                        current_key += ch
                    elif ch == '=':
                        state = 'value'
                    elif not ch.isspace() or current_key:
                        current_key += ch
            else:
                if in_single:
                    if ch == "'":
                        in_single = False
                    current_value += ch
                elif in_double:
                    if ch == '\\':
                        current_value += ch
                        continue
                    if ch == '"':
                        in_double = False
                    current_value += ch
                elif bracket_depth > 0:
                    if ch == '[':
                        bracket_depth += 1
                    elif ch == ']':
                        bracket_depth -= 1
                    current_value += ch
                elif brace_depth > 0:
                    if ch == '{':
                        brace_depth += 1
                    elif ch == '}':
                        brace_depth -= 1
                    current_value += ch
                else:
                    if ch == "'":
                        in_single = True
                        current_value += ch
                    elif ch == '"':
                        in_double = True
                        current_value += ch
                    elif ch == '[':
                        bracket_depth += 1
                        current_value += ch
                    elif ch == '{':
                        brace_depth += 1
                        current_value += ch
                    elif ch == ',':
                        key = process_key(current_key, key_has_quotes, key_quote_char)
                        result[key] = self._parse_value(current_value.strip())
                        current_key = ''
                        current_value = ''
                        key_has_quotes = False
                        key_quote_char = None
                        state = 'key'
                    else:
                        current_value += ch

        if current_key.strip():
            key = process_key(current_key, key_has_quotes, key_quote_char)
            result[key] = self._parse_value(current_value.strip())

        return result

    def _unescape_string(self, s: str) -> str:
        result = []
        i = 0
        while i < len(s):
            if s[i] == '\\' and i + 1 < len(s):
                next_char = s[i + 1]
                escape_map = {
                    'n': '\n',
                    't': '\t',
                    'r': '\r',
                    '\\': '\\',
                    '"': '"',
                    "'": "'",
                    '0': '\0',
                }
                if next_char in escape_map:
                    result.append(escape_map[next_char])
                    i += 2
                    continue
                elif next_char == 'u' and i + 6 <= len(s):
                    hex_str = s[i + 2:i + 6]
                    try:
                        code_point = int(hex_str, 16)
                        result.append(chr(code_point))
                        i += 6
                        continue
                    except ValueError:
                        pass
                elif next_char == 'U' and i + 10 <= len(s):
                    hex_str = s[i + 2:i + 10]
                    try:
                        code_point = int(hex_str, 16)
                        result.append(chr(code_point))
                        i += 10
                        continue
                    except ValueError:
                        pass
                result.append(next_char)
                i += 2
                continue
            result.append(s[i])
            i += 1
        return ''.join(result)


class ConfigSerializer:
    def __init__(self, sort_keys: bool = False, sort_sections: bool = False,
                 preserve_comments: bool = True, indent: int = 2):
        self.sort_keys = sort_keys
        self.sort_sections = sort_sections
        self.preserve_comments = preserve_comments
        self.indent = indent

    def serialize(self, root: ConfigNode) -> str:
        lines: List[str] = []
        self._serialize_section(root, [], lines, is_root=True)
        return '\n'.join(lines) + '\n'

    def _serialize_section(self, node: ConfigNode, path: List[str],
                           lines: List[str], is_root: bool = False):
        if not is_root:
            if self.preserve_comments and node._section_comment:
                for comment_line in node._section_comment.split('\n'):
                    lines.append(f'# {comment_line}')

            section_name = self._format_section_name(path)
            lines.append(f'[{section_name}]')

        keys = node.keys()
        if self.sort_keys:
            keys = sorted(keys)

        first_key = True
        for key in keys:
            value = node._keys[key]
            comment = node._comments.get(key, '')
            inline_comment = node._inline_comments.get(key, '')

            if first_key and not is_root:
                first_key = False

            if self.preserve_comments and comment:
                if lines and lines[-1] != '' and not is_root:
                    lines.append('')
                for comment_line in comment.split('\n'):
                    lines.append(f'# {comment_line}')

            value_str = self._format_value(value)
            line = f'{key} = {value_str}'

            if self.preserve_comments and inline_comment:
                line = f'{line}  # {inline_comment}'

            lines.append(line)

        sections = node.sections()
        if self.sort_sections:
            sections = sorted(sections)

        first_section = True
        for section_name in sections:
            child = node._sections[section_name]
            if lines:
                lines.append('')
            new_path = path + [section_name]
            self._serialize_section(child, new_path, lines)

    def _format_section_name(self, path: List[str]) -> str:
        parts = []
        for part in path:
            if BARE_KEY_RE.match(part):
                parts.append(part)
            else:
                parts.append('"' + self._escape_string(part) + '"')
        return '.'.join(parts)

    def _format_value(self, value: Any) -> str:
        if isinstance(value, bool):
            return 'true' if value else 'false'
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return repr(value)
        if isinstance(value, str):
            return self._format_string(value)
        if isinstance(value, list):
            return self._format_array(value)
        if isinstance(value, dict):
            return self._format_inline_table(value)
        return str(value)

    def _format_string(self, s: str) -> str:
        if not s:
            return '""'

        has_control_chars = any(ord(c) < 32 for c in s)
        has_newline = '\n' in s or '\r' in s or '\t' in s

        if has_newline or has_control_chars or "'" in s and '"' in s:
            return '"' + self._escape_string(s) + '"'

        needs_quoting = (
            s[0].isdigit() or
            s.lower() in TRUE_VALUES or
            s.lower() in FALSE_VALUES or
            any(c in s for c in ' \t=[]{}#;,') or
            s.startswith('"') or s.startswith("'") or
            any(ord(c) > 126 for c in s)
        )

        if not needs_quoting:
            return s

        if "'" not in s and not has_control_chars:
            return f"'{s}'"

        return '"' + self._escape_string(s) + '"'

    def _escape_string(self, s: str) -> str:
        result = []
        for ch in s:
            if ch == '\\':
                result.append('\\\\')
            elif ch == '"':
                result.append('\\"')
            elif ch == '\n':
                result.append('\\n')
            elif ch == '\t':
                result.append('\\t')
            elif ch == '\r':
                result.append('\\r')
            elif ch == '\0':
                result.append('\\0')
            elif ord(ch) < 32:
                result.append(f'\\u{ord(ch):04x}')
            elif ord(ch) > 0x10ffff:
                result.append(f'\\U{ord(ch):08x}')
            else:
                result.append(ch)
        return ''.join(result)

    def _format_array(self, arr: List[Any]) -> str:
        if not arr:
            return '[]'

        items = [self._format_value(v) for v in arr]
        total_len = sum(len(item) for item in items) + len(items) * 2 + 2

        if total_len < 80:
            return '[' + ', '.join(items) + ']'

        lines = ['[']
        for item in items:
            lines.append(' ' * self.indent + item + ',')
        lines.append(']')
        return '\n'.join(lines)

    def _format_inline_table(self, table: Dict[str, Any]) -> str:
        if not table:
            return '{}'

        items = []
        for k, v in table.items():
            key_str = self._format_key(k)
            val_str = self._format_value(v)
            items.append(f'{key_str} = {val_str}')

        total_len = sum(len(item) for item in items) + len(items) * 2 + 2

        if total_len < 80:
            return '{ ' + ', '.join(items) + ' }'

        lines = ['{']
        for item in items:
            lines.append(' ' * self.indent + item + ',')
        lines.append('}')
        return '\n'.join(lines)

    def _format_key(self, key: str) -> str:
        if BARE_KEY_RE.match(key):
            return key
        return '"' + self._escape_string(key) + '"'


class Config:
    def __init__(self, duplicate_key_strategy: str = 'error',
                 duplicate_section_strategy: str = 'merge',
                 sort_keys: bool = False,
                 sort_sections: bool = False,
                 preserve_comments: bool = True):
        self.parser = ConfigParser(
            duplicate_key_strategy=duplicate_key_strategy,
            duplicate_section_strategy=duplicate_section_strategy,
            preserve_comments=preserve_comments,
        )
        self.serializer = ConfigSerializer(
            sort_keys=sort_keys,
            sort_sections=sort_sections,
            preserve_comments=preserve_comments,
        )
        self.root = ConfigNode()

    def load(self, text: str) -> 'Config':
        self.root = self.parser.parse(text)
        return self

    def load_file(self, filepath: str) -> 'Config':
        with open(filepath, 'r', encoding='utf-8') as f:
            return self.load(f.read())

    def dump(self) -> str:
        return self.serializer.serialize(self.root)

    def dump_file(self, filepath: str) -> None:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(self.dump())

    def get(self, key: str, default: Any = None) -> Any:
        return self.root.get(key, default)

    def set(self, key: str, value: Any, comment: str = ''):
        self.root.set(key, value, comment=comment)

    def section(self, name: str) -> ConfigNode:
        return self.root.section(name)

    def __getitem__(self, key: str) -> Any:
        return self.root[key]

    def __setitem__(self, key: str, value: Any):
        self.root[key] = value

    def __contains__(self, key: str) -> bool:
        return key in self.root

    def keys(self) -> List[str]:
        return self.root.keys()

    def sections(self) -> List[str]:
        return self.root.sections()


def main():
    sample_config = '''# 主配置文件
# 示例配置演示各种特性

; 全局设置
[general]
app_name = MyApp
version = 1.0.0
debug = true
port = 8080
host = "localhost"
description = '这是一个测试应用'
tags = [python, config, parser]  # 应用标签

# 数据库配置
[database]
type = postgresql
host = db.example.com
port = 5432
name = mydb
enabled = yes

[database.credentials]
username = admin
password = "secret\\tpass"  # 包含转义字符

; 嵌套小节示例
[server]
host = 0.0.0.0
port = 3000

[server.tls]
enabled = false
cert_file = /etc/ssl/cert.pem
key_file = /etc/ssl/key.pem

[server.tls.ciphers]
modern = [TLS_AES_256_GCM_SHA384, TLS_CHACHA20_POLY1305_SHA256]
legacy = [TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384]

# 内联表示例
[user]
profile = { name = "John Doe", age = 30, active = true }

# 复杂数组
[features]
enabled = [auth, logging, caching]
retry_policy = [
    1,
    2,
    4,
    8,
    16,
]

# 空小节
[empty]
'''

    print('=' * 60)
    print('1. 解析示例配置')
    print('=' * 60)

    config = Config(
        duplicate_key_strategy='overwrite',
        duplicate_section_strategy='merge',
        preserve_comments=True,
    )
    config.load(sample_config)

    print('\n解析成功!')
    print(f'根节点 keys: {config.keys()}')
    print(f'根节点 sections: {config.sections()}')

    print('\n[general] 节内容:')
    general = config['general']
    for key, value in general.items():
        print(f'  {key} = {value!r} (type: {type(value).__name__})')

    print('\n[database.credentials] 节内容:')
    creds = config['database']['credentials']
    for key, value in creds.items():
        print(f'  {key} = {value!r}')

    print('\n[user] profile 内联表:')
    profile = config['user']['profile']
    print(f'  type: {type(profile).__name__}')
    for k, v in profile.items():
        print(f'    {k} = {v!r} (type: {type(v).__name__})')

    print('\n[features] retry_policy 数组:')
    retry = config['features']['retry_policy']
    print(f'  type: {type(retry).__name__}')
    print(f'  values: {retry}')

    print()
    print('=' * 60)
    print('2. 序列化回文本')
    print('=' * 60)
    print()
    output = config.dump()
    print(output)

    print()
    print('=' * 60)
    print('3. 往返验证 (解析 -> 序列化 -> 再解析)')
    print('=' * 60)

    config2 = Config().load(output)
    output2 = config2.dump()

    if output == output2:
        print('✓ 往返验证通过: 输出完全一致')
    else:
        print('✗ 往返验证失败: 输出有差异')
        print('第一次输出:')
        print(output)
        print('\n第二次输出:')
        print(output2)

    print()
    print('=' * 60)
    print('4. 编程式构建配置')
    print('=' * 60)

    cfg = Config(sort_keys=True, sort_sections=True)
    cfg.set('title', 'My Config')
    cfg.section('database').set('host', 'localhost')
    cfg.section('database').set('port', 5432)
    cfg.section('database').set('credentials', {
        'username': 'admin',
        'password': 'secret',
    })
    cfg['database']['options'] = ['utf8mb4', 'sslmode=prefer']
    cfg.section('server').set('port', 8080, comment='服务器监听端口')
    cfg['server']['host'] = '0.0.0.0'

    print('\n编程构建的配置:')
    print(cfg.dump())

    print()
    print('=' * 60)
    print('5. 重复键策略演示')
    print('=' * 60)

    test_duplicate = '''
[test]
key = value1
key = value2
'''

    print('\n策略: error (默认)')
    try:
        Config().load(test_duplicate)
        print('  未报错 - 异常')
    except DuplicateKeyError as e:
        print(f'  正确报错: {e}')

    print('\n策略: overwrite')
    cfg_over = Config(duplicate_key_strategy='overwrite').load(test_duplicate)
    print(f'  key = {cfg_over["test"]["key"]!r}')

    print()
    print('=' * 60)
    print('6. 特殊字符处理')
    print('=' * 60)

    cfg_special = Config()
    cfg_special.section('test')
    cfg_special['test']['simple'] = 'hello'
    cfg_special['test']['with_space'] = 'hello world'
    cfg_special['test']['with_quotes'] = 'say "hello"'
    cfg_special['test']['with_newline'] = 'line1\nline2'
    cfg_special['test']['number_like'] = '12345'
    cfg_special['test']['bool_like'] = 'true'

    print('\n包含特殊字符的配置序列化结果:')
    print(cfg_special.dump())

    print('重新解析验证...')
    cfg_reload = Config().load(cfg_special.dump())
    for key in ['simple', 'with_space', 'with_quotes', 'with_newline', 'number_like', 'bool_like']:
        original = cfg_special['test'][key]
        reloaded = cfg_reload['test'][key]
        status = '✓' if original == reloaded else '✗'
        print(f'  {status} {key}: {original!r} == {reloaded!r}')

    print()
    print('=' * 60)
    print('所有演示完成!')
    print('=' * 60)


if __name__ == '__main__':
    main()
