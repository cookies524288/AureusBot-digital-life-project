"""自动画像正文只保留每个人物的最新三份，审计键保持可追溯。"""

EXPIRE_PROFILE_BODY = """UPDATE people_profile_refresh_versions SET summary='', facts='[]',
    operation_ids='[]', manual_version=''"""

PROFILE_RETENTION = (
    EXPIRE_PROFILE_BODY
    + """ WHERE id IN (SELECT id FROM (
        SELECT id, row_number() OVER (PARTITION BY person_id ORDER BY id DESC) AS revision
        FROM people_profile_refresh_versions) WHERE revision > 3)
    AND (summary <> '' OR facts <> '[]' OR operation_ids <> '[]' OR manual_version <> '')"""
)
