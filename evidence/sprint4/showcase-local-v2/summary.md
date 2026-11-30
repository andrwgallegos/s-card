# Sprint 4 Spark run showcase-local-v2

Status: **passed**. Master `local[2]`, Spark 4.1.4, application `local-1795004577570`.

## Lakehouse layers

| layer | table | rows | parquet_files | bytes |
| --- | --- | --- | --- | --- |
| bronze | sms_raw | 5574 | 1 | 673719 |
| bronze | split_registry | 5159 | 1 | 664621 |
| silver | messages | 5159 | 12 | 1019196 |
| silver | rejected | 0 | 1 | 503 |
| gold | message_features | 5159 | 12 | 754436 |
| gold | label_split_summary | 6 | 1 | 2673 |
| gold | token_stats | 1818 | 1 | 20014 |
| predictions | test | 1032 | 4 | 159206 |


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
| split_counts | {'train': 3095, 'validation': 1032, 'test': 1032} | {'validation': 1032, 'test': 1032, 'train': 3095} | True |
| browser_predictions_sha256 | f15fb0ab749152102f31b42ab35e0563fc189eae9f4c46b54bfe5a982cecab68 | f15fb0ab749152102f31b42ab35e0563fc189eae9f4c46b54bfe5a982cecab68 | True |


## Executors

| executor_id | host_port | cores | completed_tasks | failed_tasks | task_time_ms |
| --- | --- | --- | --- | --- | --- |
| driver | localhost:40355 | 2 | 2798 | 0 | 96949 |


## Partitions processed per executor host (Gold features)

| partition | executor_host | rows |
| --- | --- | --- |
| 0 | 031858182e26 | 1292 |
| 1 | 031858182e26 | 1279 |
| 2 | 031858182e26 | 1241 |
| 3 | 031858182e26 | 1347 |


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
| true_positive | 111 | 137.4 | 0.949 |
| false_negative | 17 | 124.4 | 0.09 |
| false_positive | 1 | 3.0 | 0.929 |
| true_negative | 903 | 70.3 | 0.005 |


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
| ham | 898 | 6 | 0.228 |
| spam | 118 | 10 | 0.836 |


## Spark ML

### Validation grid (LogisticRegression)

| reg_param | class_weighted | validation_auc_pr | validation_auc_roc | iterations |
| --- | --- | --- | --- | --- |
| 0.001 | False | 0.9919039412590465 | 0.9983259934584977 | 66 |
| 0.001 | True | 0.9918840886087709 | 0.998317408809567 | 73 |
| 0.01 | False | 0.9919442034596929 | 0.9983860860010131 | 61 |
| 0.01 | True | 0.9918739827716659 | 0.9983603320542207 | 68 |
| 0.1 | False | 0.9914539815477345 | 0.9983431627563591 | 50 |
| 0.1 | True | 0.9911795008920034 | 0.9982315623202589 | 75 |


Selected: regParam=0.01, class_weighted=False; vocabulary 2671 tokens.


### Held-out test results

| model | tp | fp | fn | tn | accuracy | precision | recall | f1 | false_positive_rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Spark LR @0.5 | 111 | 1 | 17 | 903 | 0.9826 | 0.9911 | 0.8672 | 0.925 | 0.0011 |
| Spark NB @0.5 | 116 | 7 | 12 | 897 | 0.9816 | 0.9431 | 0.9062 | 0.9243 | 0.0077 |
| Spark LR protect (t=0.139) | 116 | 5 | 12 | 899 | 0.9835 | 0.9587 | 0.9062 | 0.9317 | 0.0055 |
| Spark LR catch (t=0.079) | 117 | 7 | 11 | 897 | 0.9826 | 0.9435 | 0.9141 | 0.9286 | 0.0077 |
| Sprint 1 browser LR protect | 111 | 5 | 17 | 899 | 0.9787 | 0.9569 | 0.8672 | 0.9098 | 0.0055 |
| Sprint 1 browser LR catch | 118 | 19 | 10 | 885 | 0.9719 | 0.8613 | 0.9219 | 0.8906 | 0.021 |


Test AUC-ROC: LR 0.9879, NB 0.9680. Test AUC-PR: LR 0.9700, NB 0.9478.


### Sample test predictions (contacts masked)

| message_id | label | spam_probability | predicted | outcome | review_decision | text_masked |
| --- | --- | --- | --- | --- | --- | --- |
| 0183c2a122bb | spam | 0.7168 | spam | true_positive | spam | Refused a loan? Secured or Unsecured? Can't get credit? Call free now [number] or text back 'help' & we will! |
| 032aec40c651 | spam | 0.9993 | spam | true_positive | spam | URGENT! We are trying to contact U Todays draw shows that you have won a £800 prize GUARANTEED. Call [number]  |
| 043de9073959 | spam | 0.9444 | spam | true_positive | spam | I don't know u and u don't know me. Send CHAT to [number] now and let's find each other! Only 150p/Msg rcvd. H |
| 05dc2565cb87 | spam | 0.0465 | ham | false_negative | ham | dating:i have had two of these. Only started after i sent a text to talk sport radio last week. Any connection |
| 2e7f3610a5e7 | spam | 0.0166 | ham | false_negative | ham | (Bank of Granite issues Strong-Buy) EXPLOSIVE PICK FOR OUR MEMBERS *****UP OVER 300% *********** Nasdaq Symbol |
| 34ea67114771 | spam | 0.0643 | ham | false_negative | review | You have an important customer service announcement from PREMIER. |
| 3c2308b1bc64 | ham | 0.929 | spam | false_positive | review | 645 |
| 001e42173e49 | ham | 0.0029 | ham | true_negative | ham | The LAY MAN! Just to let you know you are missed and thought off. Do have a great day. And if you can send me  |
| 003b3dbaaae6 | ham | 0.0106 | ham | true_negative | ham | That's the trouble with classes that go well - you're due a dodgey one … Expecting mine tomo! See you for reco |
| 005feadad6d8 | ham | 0.002 | ham | true_negative | ham | Dai i downloaded but there is only exe file which i can only run that exe after installing. |


### Post-review slices at the fixed 0.5 cutoff

| slice | rows | sent_for_review | tp | fp | fn | tn | accuracy | precision | recall | f1 | false_positive_rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| No digits or detected URL | 769 | 1 | 1 | 0 | 8 | 760 | 0.9895968790637191 | 1.0 | 0.1111111111111111 | 0.19999999999999998 | 0.0 |
| Digits only | 1 | 1 | 0 | 1 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 |


### Project-authored probes

Project-authored examples. Scenario labels describe the assumed sender, which the text alone may not identify. These examples were never used in fitting or threshold selection. They do not estimate accuracy on real recent SMS.
| id | expected | decision |
| --- | --- | --- |
| parcel-fee | spam | ham |
| toll-notice | spam | ham |
| task-job | spam | ham |
| fraud-alert | spam | ham |
| parcel-pickup | ham | ham |
| toll-reminder | ham | ham |
| code-only | review | review |
| unknown-greeting | review | ham |


## Timings (seconds)

| phase | seconds |
| --- | --- |
| bronze | 7.097 |
| silver | 9.06 |
| gold | 3.329 |
| spark_sql_gold | 1.576 |
| spark_ml | 69.814 |
| spark_sql_predictions | 1.41 |
| total | 99.703 |
