# Sprint 4 Spark run 20261115T023204Z

Status: **passed**. Master `spark://spark-master:7077`, Spark 4.1.4, application `app-20261115023205-0000`.

## Lakehouse layers

| layer | table | rows | parquet_files | bytes |
| --- | --- | --- | --- | --- |
| bronze | sms_raw | 5574 | 1 | 673719 |
| bronze | split_registry | 5159 | 1 | 664621 |
| silver | messages | 5159 | 24 | 1089304 |
| silver | rejected | 0 | 1 | 503 |
| gold | message_features | 5159 | 24 | 831320 |
| gold | label_split_summary | 6 | 1 | 2673 |
| gold | token_stats | 1818 | 1 | 20237 |
| predictions | test | 1032 | 8 | 174256 |


## Reconciliation with the Sprint 1 manifest

| check | expected | observed | passed |
| --- | --- | --- | --- |
| raw_file_sha256 | 7d039a24a6083ed9ef0f806ebad56bbb976e3aeb8de05669173bfdc4996c239d | 7d039a24a6083ed9ef0f806ebad56bbb976e3aeb8de05669173bfdc4996c239d | True |
| registry_csv_sha256 | a0dfde8d8c3eea148fc9e80c97ad38002deb8d5072c561bf0d2b11fecead5b9a | a0dfde8d8c3eea148fc9e80c97ad38002deb8d5072c561bf0d2b11fecead5b9a | True |
| raw_rows | 5574 | 5574 | True |
| duplicate_rows_removed | 415 | 415 | True |
| conflicting_groups_removed | 0 | 0 | True |
| silver_rows | 5159 | 5159 | True |
| cleaned_not_in_registry | 0 | 0 | True |
| registry_not_in_cleaned | 0 | 0 | True |
| registry_field_mismatches | 0 | 0 | True |
| rejected_rows | 0 | 0 | True |
| split_counts | {'train': 3095, 'validation': 1032, 'test': 1032} | {'train': 3095, 'validation': 1032, 'test': 1032} | True |


## Executors

| executor_id | host_port | cores | completed_tasks | failed_tasks | task_time_ms |
| --- | --- | --- | --- | --- | --- |
| driver | spark-master:37521 | 0 | 0 | 0 | 148549 |
| 1 | spark-worker-1:36571 | 2 | 3095 | 0 | 114605 |
| 0 | spark-worker-2:37273 | 2 | 2189 | 0 | 94348 |


## Partitions processed per executor host (Gold features)

| partition | executor_host | rows |
| --- | --- | --- |
| 0 | spark-worker-1 | 634 |
| 1 | spark-worker-2 | 634 |
| 2 | spark-worker-1 | 621 |
| 3 | spark-worker-2 | 662 |
| 4 | spark-worker-2 | 658 |
| 5 | spark-worker-1 | 645 |
| 6 | spark-worker-1 | 620 |
| 7 | spark-worker-1 | 685 |


## Spark SQL

### q1_spam_vs_ham_profile: How do spam and ham messages differ in length, numbers, links and money symbols?

```sql
SELECT label,
              COUNT(*) AS messages,
              ROUND(AVG(char_count), 1) AS avg_chars,
              ROUND(AVG(word_count), 1) AS avg_words,
              ROUND(100 * AVG(CAST(has_long_number AS INT)), 1) AS pct_with_long_number,
              ROUND(100 * AVG(CAST(has_url AS INT)), 1) AS pct_with_url,
              ROUND(100 * AVG(CAST(has_currency AS INT)), 1) AS pct_with_currency,
              ROUND(AVG(upper_ratio), 3) AS avg_upper_ratio
         FROM gold_message_features
        GROUP BY label
        ORDER BY label
```

| label | messages | avg_chars | avg_words | pct_with_long_number | pct_with_url | pct_with_currency | avg_upper_ratio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ham | 4517 | 70.9 | 14.2 | 0.1 | 0.2 | 0.4 | 0.076 |
| spam | 642 | 137.4 | 23.7 | 76.5 | 18.1 | 33.3 | 0.165 |


### q2_split_balance: Is the spam share the same in the train, validation and test splits?

```sql
SELECT split,
              COUNT(*) AS messages,
              CAST(SUM(label_index) AS INT) AS spam_messages,
              ROUND(100 * AVG(label_index), 2) AS spam_pct
         FROM gold_message_features
        GROUP BY split
        ORDER BY CASE split WHEN 'train' THEN 1 WHEN 'validation' THEN 2 ELSE 3 END
```

| split | messages | spam_messages | spam_pct |
| --- | --- | --- | --- |
| train | 3095 | 385 | 12.44 |
| validation | 1032 | 129 | 12.5 |
| test | 1032 | 128 | 12.4 |


### q3_top_spam_tokens: Which words (seen in at least 20 training messages) are most often spam?

```sql
SELECT token, docs, spam_docs, ROUND(spam_rate, 3) AS spam_rate
         FROM gold_token_stats
        WHERE docs >= 20
        ORDER BY spam_rate DESC, docs DESC, token
        LIMIT 15
```

| token | docs | spam_docs | spam_rate |
| --- | --- | --- | --- |
| claim | 48 | 48 | 1.0 |
| prize | 44 | 44 | 1.0 |
| 150p | 36 | 36 | 1.0 |
| uk | 32 | 32 | 1.0 |
| 500 | 26 | 26 | 1.0 |
| guaranteed | 25 | 25 | 1.0 |
| 18 | 24 | 24 | 1.0 |
| 1000 | 21 | 21 | 1.0 |
| tone | 21 | 21 | 1.0 |
| www | 51 | 50 | 0.98 |
| 100 | 28 | 27 | 0.964 |
| 16 | 24 | 23 | 0.958 |
| co | 22 | 21 | 0.955 |
| video | 21 | 20 | 0.952 |
| service | 37 | 35 | 0.946 |


### q4_test_outcomes: Where does the Spark model go right and wrong on the held-out test split?

```sql
SELECT outcome,
              COUNT(*) AS messages,
              ROUND(AVG(char_count), 1) AS avg_chars,
              ROUND(AVG(spam_probability), 3) AS avg_spam_probability
         FROM test_predictions
        GROUP BY outcome
        ORDER BY CASE outcome WHEN 'true_positive' THEN 1 WHEN 'false_negative' THEN 2
                              WHEN 'false_positive' THEN 3 ELSE 4 END
```

| outcome | messages | avg_chars | avg_spam_probability |
| --- | --- | --- | --- |
| true_positive | 109 | 137.9 | 0.944 |
| false_negative | 19 | 123.2 | 0.133 |
| false_positive | 2 | 63.5 | 0.882 |
| true_negative | 902 | 70.3 | 0.01 |


### q5_agreement_with_browser_model: How often does the Spark model (threshold 0.5) agree with the Sprint 1 browser model (its 'protect' threshold) on the test split?

```sql
SELECT p.label,
              SUM(CASE WHEN p.predicted_spam = b.baseline_spam THEN 1 ELSE 0 END) AS agree,
              SUM(CASE WHEN p.predicted_spam <> b.baseline_spam THEN 1 ELSE 0 END) AS disagree,
              -- Pearson correlation; TRY_DIVIDE gives NULL instead of an ANSI error when a score is constant
              ROUND(TRY_DIVIDE(COVAR_POP(p.spam_probability, b.spam_score),
                               STDDEV_POP(p.spam_probability) * STDDEV_POP(b.spam_score)), 3) AS score_correlation
         FROM test_predictions p
         JOIN baseline_predictions b ON p.message_id = b.message_id
        GROUP BY p.label
        ORDER BY p.label
```

| label | agree | disagree | score_correlation |
| --- | --- | --- | --- |
| ham | 899 | 5 | 0.362 |
| spam | 116 | 12 | 0.823 |


## Spark ML

### Validation grid (LogisticRegression)

| reg_param | class_weighted | validation_auc_pr | validation_auc_roc | iterations |
| --- | --- | --- | --- | --- |
| 0.001 | False | 0.9825997514062297 | 0.991286581335258 | 62 |
| 0.001 | True | 0.9811731174600283 | 0.9899302068041945 | 67 |
| 0.01 | False | 0.9855438287408715 | 0.9958278606196405 | 50 |
| 0.01 | True | 0.9837870831099097 | 0.9938448067166303 | 60 |
| 0.1 | False | 0.9829531641824234 | 0.9965060478851719 | 48 |
| 0.1 | True | 0.9842361745763987 | 0.9966777408637875 | 61 |


Selected: regParam=0.01, class_weighted=False; vocabulary 2671 tokens.


### Held-out test results

| model | tp | fp | fn | tn | accuracy | precision | recall | f1 | false_positive_rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Spark LR @0.5 | 109 | 2 | 19 | 902 | 0.9797 | 0.982 | 0.8516 | 0.9121 | 0.0022 |
| Spark NB @0.5 | 116 | 7 | 12 | 897 | 0.9816 | 0.9431 | 0.9062 | 0.9243 | 0.0077 |
| Spark LR protect (t=0.109) | 118 | 11 | 10 | 893 | 0.9797 | 0.9147 | 0.9219 | 0.9183 | 0.0122 |
| Spark LR catch (t=0.044) | 120 | 25 | 8 | 879 | 0.968 | 0.8276 | 0.9375 | 0.8791 | 0.0277 |
| Sprint 1 browser LR protect | 111 | 5 | 17 | 899 | 0.9787 | 0.9569 | 0.8672 | 0.9098 | 0.0055 |
| Sprint 1 browser LR catch | 118 | 19 | 10 | 885 | 0.9719 | 0.8613 | 0.9219 | 0.8906 | 0.021 |


Test AUC-ROC: LR 0.9867, NB 0.9680. Test AUC-PR: LR 0.9380, NB 0.9478.


### Sample test predictions (contacts masked)

| message_id | label | spam_probability | predicted | outcome | text_masked |
| --- | --- | --- | --- | --- | --- |
| 0183c2a122bb | spam | 0.6208 | spam | true_positive | Refused a loan? Secured or Unsecured? Can't get credit? Call free now [number] or text back 'help' & we will! |
| 032aec40c651 | spam | 0.9942 | spam | true_positive | URGENT! We are trying to contact U Todays draw shows that you have won a £800 prize GUARANTEED. Call [number]  |
| 043de9073959 | spam | 0.9627 | spam | true_positive | I don't know u and u don't know me. Send CHAT to [number] now and let's find each other! Only 150p/Msg rcvd. H |
| 05dc2565cb87 | spam | 0.0351 | ham | false_negative | dating:i have had two of these. Only started after i sent a text to talk sport radio last week. Any connection |
| 2e7f3610a5e7 | spam | 0.111 | ham | false_negative | (Bank of Granite issues Strong-Buy) EXPLOSIVE PICK FOR OUR MEMBERS *****UP OVER 300% *********** Nasdaq Symbol |
| 34ea67114771 | spam | 0.0374 | ham | false_negative | You have an important customer service announcement from PREMIER. |
| 3c2308b1bc64 | ham | 0.9998 | spam | false_positive | 645 |
| 4bf6f379e727 | ham | 0.7648 | spam | false_positive | I (Career Tel) have added u as a contact on [link] to send FREE SMS. To remove from phonebook - sms NO to  &lt |
| 001e42173e49 | ham | 0.0081 | ham | true_negative | The LAY MAN! Just to let you know you are missed and thought off. Do have a great day. And if you can send me  |
| 003b3dbaaae6 | ham | 0.0079 | ham | true_negative | That's the trouble with classes that go well - you're due a dodgey one … Expecting mine tomo! See you for reco |
| 005feadad6d8 | ham | 0.0026 | ham | true_negative | Dai i downloaded but there is only exe file which i can only run that exe after installing. |


## Timings (seconds)

| phase | seconds |
| --- | --- |
| bronze | 9.639 |
| silver | 12.567 |
| gold | 7.587 |
| spark_sql_gold | 4.821 |
| spark_ml | 96.379 |
| spark_sql_predictions | 7.063 |
| total | 149.195 |
