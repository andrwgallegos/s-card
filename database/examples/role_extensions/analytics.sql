-- Rithvik example: a window-function report on public message lengths.
-- This can become a fifth named backend query after review and testing.
SELECT label, count(*) AS messages,
       round(avg(char_count), 1) AS average_characters,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS percent_of_corpus
FROM public_message
GROUP BY label
ORDER BY label;
