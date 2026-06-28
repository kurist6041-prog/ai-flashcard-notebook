import json
import re
import time
from uuid import uuid4

import boto3
from botocore.config import Config as BotoConfig


class AiService:
    def __init__(self, config):
        self.enabled = config["BEDROCK_CONFIGURED"]
        self.knowledge_base_id = config["BEDROCK_KNOWLEDGE_BASE_ID"]
        self.data_source_id = config["BEDROCK_DATA_SOURCE_ID"]
        self.generation_model_arn = self._normalize_model_arn(config["BEDROCK_GENERATION_MODEL_ARN"])
        self.number_of_results = config["BEDROCK_RETRIEVAL_RESULTS"]
        self.sync_after_upload = config["BEDROCK_SYNC_AFTER_UPLOAD"]
        self.sync_wait_seconds = config["BEDROCK_SYNC_WAIT_SECONDS"]
        self.sync_poll_seconds = config["BEDROCK_SYNC_POLL_SECONDS"]
        self.client = None
        self.agent_client = None
        if self.enabled:
            session = boto3.Session(
                profile_name=config["AWS_PROFILE"] or None,
                region_name=config["AWS_REGION"],
            )
            self.client = session.client("bedrock-agent-runtime", config=BotoConfig(proxies={}))
            self.agent_client = session.client("bedrock-agent", config=BotoConfig(proxies={}))

    def _normalize_model_arn(self, model_arn):
        model_arn = (model_arn or "").strip()
        if model_arn.startswith("aws:bedrock:"):
            return f"arn:{model_arn}"
        return model_arn

    def generate_questions(self, topic, question_count=3, source_title="", source_url=""):
        topic = topic.strip()
        if not topic:
            raise ValueError("Topic is required.")
        if question_count < 1 or question_count > 100:
            raise ValueError("question_count must be between 1 and 100.")
        if not self.enabled:
            raise ValueError(
                "BEDROCK_KNOWLEDGE_BASE_ID and BEDROCK_GENERATION_MODEL_ARN must be set."
            )
        generated_text = self.generate_questions_from_knowledge_base(topic, question_count)
        return self._normalize_generated_text(generated_text, topic, source_title, source_url)

    def generate_questions_from_knowledge_base(self, topic, question_count=3):
        retrieval_results = self.retrieve_topic(topic)
        if not retrieval_results:
            raise ValueError(
                f"No Knowledge Base content was retrieved for topic '{topic}'. "
                "Upload the Markdown file, sync the Knowledge Base data source, "
                "and confirm the document contains this topic."
            )

        prompt_template = f"""
あなたはAWS資格学習アプリの問題作成者です。
Knowledge Baseから取得したMarkdown教材だけを根拠にして、4択問題を作成してください。

テーマ: {topic}
生成する問題数: {question_count}

検索結果:
$search_results$

出力は有効なJSON配列のみとし、Markdownのコードブロックでは囲まないでください。
各要素は必ず次のキーを持ってください。
- category
- importance: high, medium, low のいずれか
- question
- choices: A, B, C, D をキーにしたオブジェクト
- correct_answer: A, B, C, D のいずれか
- explanation
- difficulty: easy, normal, hard のいずれか

重要な出力ルール:
- question、choices、explanation、category は必ず自然な日本語で書く
- 英語の問題文、英語の選択肢、英語の解説を出力しない
- AWSサービス名や正式名称など、翻訳しない方が自然な固有名詞だけは英語表記のままでよい
- correct_answer、importance、difficulty の値だけは指定された英語値を使う

作問ルール:
- Knowledge Baseから取得した内容を根拠にする
- 取得内容にない事実を推測で作らない
- 外部問題集の問題文を複製しない
- 初学者にも理解できる解説にする
- AWS資格試験の学習に使いやすい問題にする
- 取得内容がテーマに対して不十分な場合は空配列 [] を返す
- 前置き、後書き、補足説明は一切出力しない
- 最初の文字は必ず [ にする
- 最後の文字は必ず ] にする
"""
        response = self.client.retrieve_and_generate(
            input={"text": topic},
            retrieveAndGenerateConfiguration={
                "type": "KNOWLEDGE_BASE",
                "knowledgeBaseConfiguration": {
                    "knowledgeBaseId": self.knowledge_base_id,
                    "modelArn": self.generation_model_arn,
                    "generationConfiguration": {
                        "inferenceConfig": {
                            "textInferenceConfig": {
                                "maxTokens": 4096,
                                "temperature": 0,
                            }
                        },
                        "promptTemplate": {
                            "textPromptTemplate": prompt_template,
                        },
                    },
                    "retrievalConfiguration": {
                        "vectorSearchConfiguration": {
                            "numberOfResults": self.number_of_results,
                        }
                    },
                },
            },
        )
        return response["output"]["text"]

    def retrieve_topic(self, topic):
        response = self.client.retrieve(
            knowledgeBaseId=self.knowledge_base_id,
            retrievalQuery={"text": topic},
            retrievalConfiguration={
                "vectorSearchConfiguration": {
                    "numberOfResults": self.number_of_results,
                }
            },
        )
        return response.get("retrievalResults", [])

    def sync_knowledge_base(self):
        if not self.enabled:
            raise ValueError("Bedrock Knowledge Base is not configured.")

        data_source_id = self._resolve_data_source_id()
        response = self.agent_client.start_ingestion_job(
            knowledgeBaseId=self.knowledge_base_id,
            dataSourceId=data_source_id,
        )
        ingestion_job = response["ingestionJob"]
        job_id = ingestion_job["ingestionJobId"]
        status = ingestion_job["status"]

        deadline = time.monotonic() + self.sync_wait_seconds
        while status in {"STARTING", "IN_PROGRESS"} and time.monotonic() < deadline:
            time.sleep(max(1, self.sync_poll_seconds))
            status_response = self.agent_client.get_ingestion_job(
                knowledgeBaseId=self.knowledge_base_id,
                dataSourceId=data_source_id,
                ingestionJobId=job_id,
            )
            ingestion_job = status_response["ingestionJob"]
            status = ingestion_job["status"]

        if status != "COMPLETE":
            raise ValueError(
                f"Knowledge Base sync did not complete. status={status}, job_id={job_id}"
            )

        return {
            "data_source_id": data_source_id,
            "ingestion_job_id": job_id,
            "status": status,
        }

    def _resolve_data_source_id(self):
        if self.data_source_id:
            return self.data_source_id

        response = self.agent_client.list_data_sources(knowledgeBaseId=self.knowledge_base_id)
        data_sources = response.get("dataSourceSummaries", [])
        if len(data_sources) == 1:
            self.data_source_id = data_sources[0]["dataSourceId"]
            return self.data_source_id
        if not data_sources:
            raise ValueError("No Bedrock Knowledge Base data source was found.")
        raise ValueError(
            "Multiple Bedrock Knowledge Base data sources were found. "
            "Set BEDROCK_DATA_SOURCE_ID explicitly."
        )

    def _normalize_generated_text(self, generated_text, topic, source_title, source_url):
        if self._is_unusable_response(generated_text):
            raise ValueError(
                "Bedrock Knowledge Base did not return usable question content. "
                "Check that the Knowledge Base has synced Markdown for this topic."
            )
        items = self._parse_json_items(generated_text)
        if not items:
            raise ValueError(
                "Bedrock returned a response, but it was not valid question JSON. "
                "Check the Knowledge Base content and model response."
            )
        return self._normalize_items(items, topic, source_title, source_url)

    def _is_unusable_response(self, text):
        clean = (text or "").strip().lower()
        unusable_phrases = [
            "sorry, i am unable to assist",
            "i'm unable to assist",
            "i am unable to assist",
            "i cannot assist",
            "i can't assist",
        ]
        return not clean or any(phrase in clean for phrase in unusable_phrases)

    def _parse_json_items(self, text):
        clean = text.strip()
        clean = re.sub(r"^```(?:json)?", "", clean).strip()
        clean = re.sub(r"```$", "", clean).strip()
        try:
            parsed = json.loads(clean)
            return parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            match = re.search(r"(\[.*\])", clean, re.DOTALL)
            if not match:
                return []
            try:
                parsed = json.loads(match.group(1))
                return parsed if isinstance(parsed, list) else []
            except json.JSONDecodeError:
                return []

    def _normalize_items(self, items, topic, source_title, source_url):
        normalized = []
        seen = set()
        for item in items:
            choices = item.get("choices") or {}
            if isinstance(choices, list):
                choices = {letter: choices[index] for index, letter in enumerate("ABCD") if index < len(choices)}
            question = str(item.get("question", "")).strip()
            if not question or question in seen or set(choices.keys()) < {"A", "B", "C", "D"}:
                continue
            seen.add(question)
            normalized.append(
                {
                    "question_id": str(uuid4()),
                    "source_title": source_title or topic,
                    "source_url": source_url,
                    "category": item.get("category", topic),
                    "importance": item.get("importance", "medium"),
                    "question": question,
                    "choices": {letter: str(choices[letter]).strip() for letter in "ABCD"},
                    "correct_answer": str(item.get("correct_answer", "A")).strip().upper()[:1],
                    "explanation": str(item.get("explanation", "")).strip(),
                    "difficulty": item.get("difficulty", "normal"),
                    "source_type": "knowledge_base",
                    "knowledge_base_id": self.knowledge_base_id,
                    "model_arn": self.generation_model_arn,
                }
            )
        return normalized
