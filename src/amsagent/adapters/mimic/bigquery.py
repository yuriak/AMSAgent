"""Optional authenticated BigQuery source."""

from .backends import SqlMimicSource


class BigQueryMimicSource(SqlMimicSource):
    def __init__(self, *, project: str, maximum_bytes_billed: int = 100_000_000_000):
        from google.cloud import bigquery

        self.client = bigquery.Client(project=project)
        self.config = bigquery.QueryJobConfig(maximum_bytes_billed=maximum_bytes_billed)
        super().__init__(self._query)

    def _query(self, sql):
        return self.client.query(sql, job_config=self.config).to_dataframe(
            create_bqstorage_client=False
        )


BigQuerySource = BigQueryMimicSource
