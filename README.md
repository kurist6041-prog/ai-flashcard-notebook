# AI資格暗記帳

公式ドキュメントや自作Markdown教材をもとに、Amazon Bedrock Knowledge Bases経由で4択問題を生成する資格学習アプリ

## 採用構成


```text
Markdownファイル
↓
Amazon S3
↓
Amazon Bedrock Knowledge Bases
↓
S3 Vectors
↓
RetrieveAndGenerate
↓
Claude Sonnet
↓
問題文生成
```

サーバレス実行基盤は次の低コスト構成を想定

```text
CloudFront
↓
Lambda Function URL
↓
Flask
↓
DynamoDB
↓
Bedrock Knowledge Bases
```

## 主な方針

- OpenSearch Serverlessは使わない
- `bedrock-runtime.invoke_model()` は使わない
- Markdown本文を毎回Claudeへ直接渡さない
- MarkdownファイルをS3へアップロードする
- Bedrock Knowledge BasesのS3 data sourceを同期する
- Knowledge BaseのベクトルストアはS3 Vectorsを使う
- アプリは `bedrock-agent-runtime.retrieve_and_generate()` を呼び出す
- 生成結果と学習統計はDynamoDBに保存する

## ローカル起動

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```


## 環境変数


| 変数 | 用途 |
| --- | --- |
| `APP_ENV` | 実行環境 |
| `SECRET_KEY` | Flaskセッション用キー |
| `DEFAULT_USER_ID` | MVP用の固定ユーザーID |
| `FRONTEND_ORIGIN` | CORS許可オリジン |
| `AWS_REGION` | AWSリージョン |
| `AWS_PROFILE` | ローカル実行時のAWS CLIプロファイル |
| `DYNAMODB_DECKS_TABLE` | Decksテーブル名 |
| `DYNAMODB_QUESTIONS_TABLE` | Questionsテーブル名 |
| `DYNAMODB_STUDY_STATS_TABLE` | StudyStatsテーブル名 |
| `DYNAMODB_STUDY_RESULTS_TABLE` | StudyResultsテーブル名 |
| `MARKDOWN_S3_BUCKET` | Markdownファイル配置先S3バケット |
| `MARKDOWN_S3_PREFIX` | Markdownファイル配置先プレフィックス |
| `BEDROCK_KNOWLEDGE_BASE_ID` | Bedrock Knowledge Base ID |
| `BEDROCK_DATA_SOURCE_ID` | Knowledge Base data source ID。空なら1件だけ自動検出 |
| `BEDROCK_GENERATION_MODEL_ARN` | Claude Sonnet系モデルのModel ARN |
| `BEDROCK_RETRIEVAL_RESULTS` | Knowledge Base検索件数 |
| `BEDROCK_SYNC_AFTER_UPLOAD` | Markdownアップロード後にKB同期を開始するか |
| `BEDROCK_SYNC_WAIT_SECONDS` | 同期完了待ち最大秒数 |
| `BEDROCK_SYNC_POLL_SECONDS` | 同期ステータス確認間隔秒数 |

`AWS_ACCESS_KEY_ID` と `AWS_SECRET_ACCESS_KEY` はローカルではAWS CLIプロファイルを利用

## AWS設定手順

### 1. S3バケットを作成

Markdown教材を保存する通常のS3バケット
配置例:

```text
s3://my-study-markdown-bucket/aws/s3.md
s3://my-study-markdown-bucket/aws/ec2.md
s3://my-study-markdown-bucket/aws/iam.md
```

アプリからMarkdownファイルを登録する場合は、`MARKDOWN_S3_BUCKET` と `MARKDOWN_S3_PREFIX` を設定

### 2. S3 Vectorsを準備

Bedrock Knowledge BasesのベクトルストアとしてS3 Vectorsを使用する

公式ドキュメント:

- [S3 Vectors with Amazon Bedrock Knowledge Bases](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-bedrock-kb.html)

### 3. Bedrockのモデルアクセスを有効化

Amazon Bedrockコンソールで次のモデルアクセスを有効化

- Claude Sonnet系モデル
- Titan Embeddings系モデル

Claude Sonnetは問題生成、Titan EmbeddingsはKnowledge Baseのベクトル化に使用する

### 4. Knowledge Baseを作成

Amazon BedrockコンソールでKnowledge Baseを作成

```text
Data source: Amazon S3
S3 URI: Markdown教材を配置したS3バケット
Embedding model: Amazon Titan Text Embeddings
Vector store: S3 Vectors
```

作成後、Data sourceをSync
S3にMarkdownファイルを置いただけでは、Knowledge Base検索対象にはならない

アプリからMarkdownファイルをアップロードした場合、`BEDROCK_SYNC_AFTER_UPLOAD=true` ならアプリが `StartIngestionJob` を呼び出して同期完了を待つ

公式ドキュメント:

- [Amazon Bedrock Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base.html)
- [Amazon S3 data source connector for Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/s3-data-source-connector.html)

### 5. Knowledge Base IDとData Source IDを設定

Knowledge Base IDを環境変数に設定

```env
BEDROCK_KNOWLEDGE_BASE_ID=
```

Data sourceが1件だけなら `BEDROCK_DATA_SOURCE_ID` は空でも自動検出
複数ある場合は明示

```env
BEDROCK_DATA_SOURCE_ID=
```

### 6. Claude SonnetのModel ARNを設定

使用するClaude SonnetのModel ARNを設定
Claude 3.5 Sonnet、Claude 3.7 Sonnet、Claude Sonnet 4などへ差し替え可能

```env
BEDROCK_GENERATION_MODEL_ARN=
```

### 7. IAM権限

Lambda実行ロールやローカルAWS CLIプロファイルに必要な権限を追加

```json
{
  "Effect": "Allow",
  "Action": [
    "bedrock:Retrieve",
    "bedrock:RetrieveAndGenerate",
    "bedrock:ListDataSources",
    "bedrock:StartIngestionJob",
    "bedrock:GetIngestionJob",
    "s3:PutObject",
    "dynamodb:PutItem",
    "dynamodb:GetItem",
    "dynamodb:UpdateItem",
    "dynamodb:DeleteItem",
    "dynamodb:Query",
    "dynamodb:Scan"
  ],
  "Resource": "*"
}
```

本番ではResourceを対象のKnowledge Base、S3バケット、DynamoDBテーブルに絞る

### 8. CloudWatch Logs保持期間

SAMテンプレートではLambdaログ保持を7日に設定

```yaml
RetentionInDays: 7
```

## API例

Knowledge Baseに同期済みの教材から問題を生成するAPI

```http
POST /api/decks/{deck_id}/questions/generate
Content-Type: application/json
```

```json
{
  "topic": "Amazon EC2",
  "question_count": 3
}
```

レスポンス例:

```json
{
  "questions": [],
  "source_type": "knowledge_base",
  "knowledge_base_id": "...",
  "model_arn": "..."
}
```

## DynamoDB設計

### Decks

- `deck_id`
- `user_id`
- `deck_name`
- `question_count`
- `average_accuracy`
- `review_question_count`
- `created_at`
- `updated_at`

### Questions

- `question_id`
- `deck_id`
- `user_id`
- `source_title`
- `source_url`
- `category`
- `importance`
- `question`
- `choices`
- `correct_answer`
- `explanation`
- `difficulty`
- `source_type`
- `knowledge_base_id`
- `model_arn`
- `created_at`
- `updated_at`

### StudyStats

- `stat_id`
- `user_id`
- `deck_id`
- `question_id`
- `total_attempts`
- `correct_count`
- `incorrect_count`
- `accuracy_rate`
- `consecutive_correct_count`
- `last_answered_at`
- `next_review_at`
- `is_review_target`
- `created_at`
- `updated_at`

### StudyResults

- `result_id`
- `user_id`
- `deck_id`
- `question_id`
- `selected_answer`
- `is_correct`
- `reviewed_at`

StudyResultsは内部保存しますが、問題ごとの履歴一覧画面は表示しません。ユーザーには暗記帳単位の総問題数、総出題回数、正解数、不正解数、正答率、復習対象数を表示

## トラブルシュート

### EC2などの topic で問題が生成されない

まずKnowledge Base検索が0件でないか確認する
S3にMarkdownをアップロードしただけでは検索対象にならない
Data source syncが必要

アプリは生成前に `retrieve()` を実行し、0件の場合は問題を保存せずエラーにする`BEDROCK_SYNC_AFTER_UPLOAD=true` の場合は、Markdownアップロード後に同期ジョブを開始して完了を待つ

### Bedrockが拒否文を返す

`Sorry, I am unable to assist you with this request.` のような返答は問題として保存しません。プロンプト、モデルARN、Knowledge Base同期状況、検索結果を確認

## 参考AWSドキュメント

- [Amazon Bedrock Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base.html)
- [RetrieveAndGenerate API](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent-runtime_RetrieveAndGenerate.html)
- [Boto3 retrieve_and_generate](https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-agent-runtime/client/retrieve_and_generate.html)
- [S3 Vectors with Amazon Bedrock Knowledge Bases](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-bedrock-kb.html)
- [Amazon S3 data source connector for Knowledge Bases](https://docs.aws.amazon.com/bedrock/latest/userguide/s3-data-source-connector.html)
- [Boto3 Bedrock Agent Runtime retrieve](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/bedrock-agent-runtime/client/retrieve.html)
- [Boto3 Bedrock Agent start_ingestion_job](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/bedrock-agent/client/start_ingestion_job.html)

