"""Optional BigQuery SQL source. Authentication uses application default credentials."""


class BigQuerySource:
    def __init__(self, *, project: str, maximum_bytes_billed: int = 100_000_000_000):
        from google.cloud import bigquery

        self.client = bigquery.Client(project=project)
        self.config = bigquery.QueryJobConfig(maximum_bytes_billed=maximum_bytes_billed)

    def __call__(self, sql):
        return self.client.query(sql, job_config=self.config).to_dataframe(
            create_bqstorage_client=False
        )
