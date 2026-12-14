"""内置 TTS 服务只在明确收到 HTTP 429 时重试，避免重复计费。"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import time

if __package__:
    from .voice_adapter import validate_output
else:
    from voice_adapter import validate_output


def retry_delay(header, attempt):
    """Retry-After 支持秒数或 HTTP 日期，缺失或格式错误时退避。"""
    if header:
        try:
            if header.isdecimal():
                return max(1, int(header))
            until = parsedate_to_datetime(header)
            return max(1, math.ceil((until - datetime.now(timezone.utc)).total_seconds()))
        except (ValueError, TypeError, OverflowError):
            pass
    return 2 ** (attempt + 1)


def validate_wav(output):
    validate_output(output)
    # libsndfile 和 FFprobe 会接受截断的 WAV。流式 TTS 另有两种未知长度标记。
    with output.open('rb') as stream:
        header = stream.read(44)
    declared = int.from_bytes(header[4:8], 'little')
    streaming = declared == 0xffffffff or (declared == 0xffffff24 and header[36:44] == b'data\x00\xff\xff\xff')
    if not streaming and declared + 8 != output.stat().st_size:
        raise ValueError('WAV 声明长度与实际长度不符，请核对文件完整性')


def synthesize(backend, output, generate, *args, **kwargs):
    for attempt in range(3):
        try:
            generate(*args, out_wav=output, **kwargs)
            break
        except ModuleNotFoundError:
            raise
        except Exception as exc:
            # requests 和 httpx 均附带 response。不要打印正文、请求头或带凭据的 URL。
            response = getattr(exc, 'response', None)
            status = getattr(response, 'status_code', None)
            if status != 429:
                reason = f'HTTP {status}' if status else type(exc).__name__
                raise RuntimeError(f'{backend} 请求失败（{reason}），请核对服务和配置') from None
            if attempt == 2:
                raise RuntimeError(f'{backend} HTTP 429 限流，已重试 2 次，请稍后续传') from None
            delay = retry_delay(response.headers.get('Retry-After'), attempt)
            if delay > 60:
                raise RuntimeError(f'{backend} HTTP 429 限流，服务要求等待超过 60 秒，请稍后续传') from None
            print(f'  {backend} HTTP 429 限流，{delay} 秒后重试（{attempt + 1}/2）', flush=True)
            time.sleep(delay)
    try:
        validate_wav(output)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValueError(f'{backend} 未返回有效的单声道 WAV') from exc
