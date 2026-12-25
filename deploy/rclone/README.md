Put `rclone.conf` here (it's ignored by git) to copy nightly backups off the server, e.g. to Cloudflare R2:

    [r2]
    type = s3
    provider = Cloudflare
    access_key_id = ...
    secret_access_key = ...
    endpoint = https://<account-id>.r2.cloudflarestorage.com

Then set `ELAKKU_RCLONE_REMOTE=r2:elakku-backups` in deploy/.env.
