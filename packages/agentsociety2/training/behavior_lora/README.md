# Pipeline Huấn luyện Mô hình Hành vi Chuyên biệt (Open LoRA — Gate G4 / `INV-H06`)

Thư mục này cung cấp quy trình tái lập đầy đủ từ chuẩn bị dữ liệu hành vi ẩn danh (*SocSci210 / Khảo sát & Log Tương tác đã rà soát PII*) → Fine-tune **LoRA / QLoRA** trên mô hình trọng số mở 7B–14B (`Qwen2.5-7B-Instruct`, `Qwen2.5-14B-Instruct`, hoặc `Llama-3.1-8B-Instruct`) → Phục vụ qua **vLLM / SGLang OpenAI-compatible** → Đấu thẳng vào tuyến **GPU Behavior LLM** của AgentSociety.

> **Lý do kiến trúc (CPU Công cụ ↔ GPU Hành vi):**
> Mô hình gốc RLHF mạnh về gọi hàm/WebApp (`CPU`), nhưng hay mắc *Hội chứng Isabella* (đồng ý >90%, kiên nhẫn vô hạn). Tuyến `behavior` dùng LoRA chỉ học **cách cảm nhận, từ chối, hoài nghi và trả lời khảo sát giống phân phối người thật**, tuyệt đối không phải gánh việc viết code hay bấm nút.

## 1. Chuẩn bị Dữ liệu (Kiểm tra Cứng Quyền riêng tư & Tách Holdout)

```bash
python packages/agentsociety2/training/behavior_lora/dataset_builder.py \
  --input benchmarks/humanity_charter/packs/open_social_pressure_gt.json \
  --output /tmp/behavior_lora_data \
  --consent-id "OPEN-ACADEMIC-SURVEY-BENCHMARK-2026" \
  --dry-run
```

## 2. Huấn luyện LoRA (7B–14B)

```bash
# Kiểm tra cấu hình + ngân sách token trên CPU (--dry-run)
python packages/agentsociety2/training/behavior_lora/train_lora.py \
  --config packages/agentsociety2/training/behavior_lora/lora_config.yaml \
  --data-dir /tmp/behavior_lora_data \
  --dry-run

# Chạy huấn luyện thật trên GPU (cần torch + transformers + peft + trl)
python packages/agentsociety2/training/behavior_lora/train_lora.py \
  --config packages/agentsociety2/training/behavior_lora/lora_config.yaml \
  --data-dir /tmp/behavior_lora_data \
  --output-dir /data/checkpoints/agentsociety_behavior_lora_v1
```

## 3. Phục vụ qua vLLM & Kích hoạt trên AgentSociety

```bash
vllm serve Qwen/Qwen2.5-7B-Instruct \
  --enable-lora \
  --lora-modules behavior-lora=/data/checkpoints/agentsociety_behavior_lora_v1 \
  --port 8010

export AGENTSOCIETY_BEHAVIOR_LLM_API_BASE="http://localhost:8010/v1"
export AGENTSOCIETY_BEHAVIOR_LLM_API_KEY="vllm-local-key"
export AGENTSOCIETY_BEHAVIOR_LLM_MODEL="behavior-lora"
export AGENTSOCIETY_BEHAVIOR_LLM_THINKING="off"
export AGENTSOCIETY_BEHAVIOR_LLM_TEMPERATURE="0.82"
```

## 4. Đánh giá Checkpoint Đã Fine-tune vs Baseline

```bash
python packages/agentsociety2/training/behavior_lora/eval_behavior_checkpoint.py \
  --candidate-model behavior-lora \
  --output /tmp/behavior_eval_report.json
```
