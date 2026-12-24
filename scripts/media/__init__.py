"""생활콕 이미지 파이프라인 (scripts/media).

- manifest.py  : 이미지 메타데이터 매니페스트(assets/images/posts/manifest.json) 읽기/쓰기
- sources.py   : 무료·저작권 안전(CC0/Public Domain) 실사 사진 검색·다운로드 (Wikimedia Commons, Openverse)
- thumbs.py    : 대표 이미지 썸네일 카드(1200×630) 자체 생성(Pillow)
- diagrams.py  : 본문 인포그래픽 SVG 자동 생성(반응형 viewBox)
- pipeline.py  : 글별 스펙 해석 → 이미지 생성 → 마크다운 이미지 줄·front matter 반영
- probe.py     : 사진 후보 검색·미리보기(큐레이션 보조)
"""
