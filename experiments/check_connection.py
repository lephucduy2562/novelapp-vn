"""Script thử kết nối tới cổng AI của NovelApp-VN."""

import sys

# Đảm bảo in tiếng Việt chuẩn trên mọi môi trường console Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from app.config import ConfigMissingError, load_config
from app.ai_gateway import AIGatewayError, call_chat, call_embedding


def main() -> None:
    try:
        config = load_config()
    except ConfigMissingError:
        print("Chưa có cấu hình khóa — bỏ qua")
        sys.exit(0)

    try:
        print("Đang thử gửi yêu cầu chat...")
        messages = [{"role": "user", "content": "Chào bạn, hãy trả lời bằng một câu tiếng Việt."}]
        result = call_chat(messages, config=config)

        print(f"Câu trả lời: {result.text}")
        print(f"Model: {result.model}")
        print(f"Số token vào: {result.input_tokens}, token ra: {result.output_tokens}")
        print(f"Lý do dừng: {result.finish_reason}")
        print(f"Thời gian: {result.elapsed_ms:.2f} ms")

        print("\nĐang thử gửi yêu cầu embedding...")
        embedding_texts = ["Xin chào thế giới.", "Đây là câu thử nghiệm embedding."]
        vectors = call_embedding(embedding_texts, config=config)
        if vectors:
            print(f"Embedding thành công: {len(vectors)} câu, số chiều: {len(vectors[0])}")
        else:
            print("Không nhận được vector embedding.")

    except AIGatewayError as e:
        print(f"Lỗi cổng AI: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
