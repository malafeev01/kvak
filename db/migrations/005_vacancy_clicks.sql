-- clicks on tracked vacancy links (kvak.me/j/<id>), per UTC day; copied from DynamoDB by deploy/sync_clicks.sh
CREATE TABLE vacancy_clicks (
  day        DATE   NOT NULL,
  vacancy_id BIGINT NOT NULL,
  clicks     INT    NOT NULL,
  PRIMARY KEY (day, vacancy_id)
);
CREATE INDEX vacancy_clicks_vacancy_idx ON vacancy_clicks (vacancy_id);
