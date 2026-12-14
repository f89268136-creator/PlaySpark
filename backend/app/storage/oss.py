from functools import cached_property

import alibabacloud_oss_v2 as oss


class StorageUnavailable(Exception):
    pass


class ObjectMissing(StorageUnavailable):
    pass


class ObjectStorage:
    def __init__(self, settings):
        self.settings = settings

    @cached_property
    def client(self):
        settings = self.settings
        access_key = settings.oss_access_key_id.get_secret_value()
        secret_key = settings.oss_access_key_secret.get_secret_value()
        if not all((settings.oss_region, settings.oss_bucket, access_key, secret_key)):
            raise StorageUnavailable("OSS runtime configuration is incomplete")
        config = oss.config.load_default()
        config.region = settings.oss_region
        if settings.oss_endpoint:
            config.endpoint = settings.oss_endpoint
        config.credentials_provider = oss.credentials.StaticCredentialsProvider(
            access_key, secret_key, settings.oss_security_token.get_secret_value() or None
        )
        return oss.Client(config)

    def put(self, key, data, content_type):
        try:
            self.client.put_object(oss.PutObjectRequest(
                bucket=self.settings.oss_bucket, key=key, body=data, content_type=content_type
            ))
        except oss.exceptions.OperationError as error:
            raise StorageUnavailable("OSS write failed") from error

    def get(self, key):
        try:
            result = self.client.get_object(oss.GetObjectRequest(bucket=self.settings.oss_bucket, key=key))
            with result.body as body:
                return body.read()
        except oss.exceptions.OperationError as error:
            source = getattr(error, "inner_error", error)
            if getattr(source, "code", None) in {"NoSuchKey", "NoSuchObject"}:
                raise ObjectMissing(key) from error
            raise StorageUnavailable("OSS read failed") from error
