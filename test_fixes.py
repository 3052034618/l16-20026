from config_engine import Config, ConfigError, DuplicateKeyError


def test_empty_inline_table():
    print('=' * 60)
    print('测试1: 空内联表 {} 的往返解析')
    print('=' * 60)

    cfg = Config()
    cfg.section('test')
    cfg['test']['empty_obj'] = {}

    print('原始值:', cfg['test']['empty_obj'])
    print('类型:', type(cfg['test']['empty_obj']))
    assert isinstance(cfg['test']['empty_obj'], dict), '原始值应该是 dict'
    assert cfg['test']['empty_obj'] == {}, '原始值应该是空 dict'

    dumped = cfg.dump()
    print('\n序列化结果:')
    print(dumped)
    assert 'empty_obj = {}' in dumped, '序列化后应该包含 empty_obj = {}'

    cfg2 = Config().load(dumped)
    reloaded = cfg2['test']['empty_obj']
    print('重新加载后的值:', reloaded)
    print('类型:', type(reloaded))

    assert isinstance(reloaded, dict), '重新加载后应该是 dict'
    assert reloaded == {}, '重新加载后应该是空 dict'
    print('✓ 空内联表测试通过!')


def test_quoted_keys_in_inline_table():
    print('\n' + '=' * 60)
    print('测试2: 内联表中带引号的复杂键名')
    print('=' * 60)

    test_config = '''
[user]
profile = { "full name" = "John Doe", "user.email" = john@example.com, "nick-name" = "JD" }

[test]
complex = { "key with spaces" = value1, 'key.with.dots' = value2, "key\\nwith\\t escape" = value3 }
'''

    cfg = Config().load(test_config)

    profile = cfg['user']['profile']
    print('profile 内联表键名:', list(profile.keys()))

    assert 'full name' in profile, '应包含带空格的键'
    assert profile['full name'] == 'John Doe', '键值应正确'

    assert 'user.email' in profile, '应包含带点号的键'
    assert profile['user.email'] == 'john@example.com', '键值应正确'

    assert 'nick-name' in profile, '应包含带连字符的键'
    assert profile['nick-name'] == 'JD', '键值应正确'

    complex_table = cfg['test']['complex']
    print('complex 内联表键名:', list(complex_table.keys()))

    assert 'key with spaces' in complex_table, '应包含带空格的键'
    assert complex_table['key with spaces'] == 'value1'

    assert 'key.with.dots' in complex_table, '应包含带点号的键'
    assert complex_table['key.with.dots'] == 'value2'

    assert 'key\nwith\t escape' in complex_table, '应包含带转义字符的键'
    assert complex_table['key\nwith\t escape'] == 'value3'

    print('\n重新序列化后再解析验证...')
    dumped = cfg.dump()
    cfg2 = Config().load(dumped)

    profile2 = cfg2['user']['profile']
    assert profile2 == profile, '往返序列化后数据应一致'

    complex2 = cfg2['test']['complex']
    assert complex2 == complex_table, '往返序列化后数据应一致'

    print('✓ 内联表带引号键名测试通过!')


def test_duplicate_section_error():
    print('\n' + '=' * 60)
    print('测试3: 重复小节报错逻辑（只对完全相同路径报错）')
    print('=' * 60)

    print('测试场景: 先声明父级，再声明子级，应该正常工作')
    valid_config = '''
[database]
host = localhost

[database.credentials]
username = admin
'''
    try:
        cfg = Config(duplicate_section_strategy='error').load(valid_config)
        print('✓ 父子级嵌套正常工作，没有误报')
        assert cfg['database']['host'] == 'localhost'
        assert cfg['database']['credentials']['username'] == 'admin'
    except ConfigError as e:
        print(f'✗ 不应该报错，但报错了: {e}')
        raise

    print('\n测试场景: 真正重复声明同一个小节，应该报错')
    duplicate_config = '''
[database]
host = localhost

[database]
port = 5432
'''
    try:
        Config(duplicate_section_strategy='error').load(duplicate_config)
        print('✗ 应该报错但没有报错')
        raise AssertionError('Expected duplicate section error')
    except ConfigError as e:
        print(f'✓ 正确捕获重复小节错误: {e}')

    print('\n测试场景: 多层嵌套后重复完整路径，应该报错')
    duplicate_nested = '''
[a.b.c]
value = 1

[a.b.c]
value = 2
'''
    try:
        Config(duplicate_section_strategy='error').load(duplicate_nested)
        print('✗ 应该报错但没有报错')
        raise AssertionError('Expected duplicate section error')
    except ConfigError as e:
        print(f'✓ 正确捕获重复小节错误: {e}')

    print('\n测试场景: merge 策略下重复小节应该合并')
    merge_config = '''
[section1]
key1 = value1

[section1]
key2 = value2
'''
    cfg = Config(duplicate_section_strategy='merge',
                 duplicate_key_strategy='overwrite').load(merge_config)
    assert cfg['section1']['key1'] == 'value1'
    assert cfg['section1']['key2'] == 'value2'
    print('✓ merge 策略正常工作')

    print('✓ 重复小节报错逻辑测试通过!')


def test_non_ascii_characters():
    print('\n' + '=' * 60)
    print('测试4: 非 ASCII 字符（中文、emoji）的往返解析')
    print('=' * 60)

    cfg = Config()
    cfg.section('i18n')

    test_values = {
        'chinese_simple': '你好世界',
        'chinese_with_quotes': '他说："你好"，然后离开了',
        'chinese_with_single_quotes': "他说：'你好'，然后离开了",
        'chinese_with_newline': '第一行\n第二行',
        'emoji_simple': '🎉 你好 🌍',
        'emoji_complex': '⭐ 项目完成度: 100% ✅',
        'mixed': '配置系统 v1.0 🚀 已发布',
        'japanese': 'こんにちは世界',
        'korean': '안녕하세요 세계',
        'arabic': 'مرحبا بالعالم',
        'special_chars': '键值 → 特殊符号: ±, ×, ÷, ∞',
    }

    for key, value in test_values.items():
        cfg['i18n'][key] = value
        print(f'设置 {key}: {value!r}')

    print('\n序列化结果:')
    dumped = cfg.dump()
    print(dumped)

    print('重新解析验证...')
    cfg2 = Config().load(dumped)

    all_pass = True
    for key, original in test_values.items():
        reloaded = cfg2['i18n'][key]
        status = '✓' if original == reloaded else '✗'
        if original != reloaded:
            all_pass = False
        print(f'  {status} {key}:')
        print(f'      原始: {original!r}')
        print(f'      重载: {reloaded!r}')

    if all_pass:
        print('✓ 非 ASCII 字符测试通过!')
    else:
        raise AssertionError('部分非 ASCII 字符往返验证失败')


def test_programmatic_roundtrip():
    print('\n' + '=' * 60)
    print('额外测试: 编程构建的空内联表往返')
    print('=' * 60)

    cfg = Config()
    cfg['meta'] = {
        'info': {},
        'tags': [],
        'nested': {
            'empty_inner': {},
            'value': 42,
        }
    }

    print('原始结构:')
    print(f'  meta.info = {cfg["meta"]["info"]!r} (type: {type(cfg["meta"]["info"]).__name__})')
    print(f'  meta.tags = {cfg["meta"]["tags"]!r} (type: {type(cfg["meta"]["tags"]).__name__})')
    print(f'  meta.nested.empty_inner = {cfg["meta"]["nested"]["empty_inner"]!r}')

    dumped = cfg.dump()
    print('\n序列化结果:')
    print(dumped)

    cfg2 = Config().load(dumped)
    print('\n重新加载后:')
    print(f'  meta.info = {cfg2["meta"]["info"]!r} (type: {type(cfg2["meta"]["info"]).__name__})')
    print(f'  meta.tags = {cfg2["meta"]["tags"]!r} (type: {type(cfg2["meta"]["tags"]).__name__})')
    print(f'  meta.nested.empty_inner = {cfg2["meta"]["nested"]["empty_inner"]!r}')

    assert isinstance(cfg2['meta']['info'], dict), 'info 应该是 dict'
    assert cfg2['meta']['info'] == {}, 'info 应该是空 dict'
    assert isinstance(cfg2['meta']['tags'], list), 'tags 应该是 list'
    assert cfg2['meta']['tags'] == [], 'tags 应该是空 list'
    assert isinstance(cfg2['meta']['nested']['empty_inner'], dict)
    assert cfg2['meta']['nested']['empty_inner'] == {}
    assert cfg2['meta']['nested']['value'] == 42

    print('✓ 编程构建的空内联表往返测试通过!')


def main():
    print('\n' + '#' * 60)
    print('# 四项修复验证测试')
    print('#' * 60)

    try:
        test_empty_inline_table()
        test_quoted_keys_in_inline_table()
        test_duplicate_section_error()
        test_non_ascii_characters()
        test_programmatic_roundtrip()

        print('\n' + '#' * 60)
        print('# 所有测试通过! ✓')
        print('#' * 60)
    except Exception as e:
        print(f'\n测试失败: {e}')
        import traceback
        traceback.print_exc()
        raise


if __name__ == '__main__':
    main()
