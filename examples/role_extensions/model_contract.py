"""Connor example: validate an export before connecting it to browser inference."""
def validate_export(model):
    if model.get('format_version') != 1:
        raise ValueError('Unsupported export format')
    assert isinstance(model['intercept'], (int, float))
    assert model['features']
    assert len(model['profiles']) >= 2
    for profile in model['profiles']:
        assert 0 <= profile['threshold'] <= 1
    for token, pair in model['features'].items():
        assert isinstance(token, str) and len(pair) == 2 and pair[0] > 0
