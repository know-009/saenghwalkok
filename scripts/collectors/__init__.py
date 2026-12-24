"""생활콕 수집 파이프라인 (무료 API 3종 + 무키 소스).

모든 키는 환경변수로만 읽는다:
    DATA_GO_KR_API_KEY, DART_API_KEY, FINLIFE_API_KEY
키 값은 로그·파일·오류 메시지에 절대 쓰지 않는다(common.sanitize가 마스킹).
"""
