import math
import os
import random
import threading
from typing import List
from urllib.parse import urlencode

import requests
from loguru import logger
from moviepy.video.io.VideoFileClip import VideoFileClip

from backend.vendor.mpt.config import config
from backend.vendor.mpt.models.schema import MaterialInfo, VideoAspect, VideoConcatMode
from backend.vendor.mpt.utils import utils

# Thread-safe counter for API key rotation
_api_key_counter = 0
_api_key_lock = threading.Lock()


def _get_tls_verify() -> bool:
    # 默认开启 TLS 证书校验，防止素材搜索和下载过程被中间人篡改。
    # 仅在企业代理、自签证书等明确需要的场景下，允许用户通过
    # `config.toml` 显式设置 `tls_verify = false` 临时关闭。
    tls_verify = config.app.get("tls_verify", True)
    if isinstance(tls_verify, str):
        tls_verify = tls_verify.strip().lower() not in ("0", "false", "no", "off")

    if not tls_verify:
        logger.warning(
            "TLS certificate verification is disabled by config.app.tls_verify=false. "
            "Only use this in trusted proxy environments."
        )

    return bool(tls_verify)


def get_api_key(cfg_key: str):
    api_keys = config.app.get(cfg_key)
    if not api_keys:
        raise ValueError(
            f"\n\n##### {cfg_key} is not set #####\n\nPlease set it in the config.toml file: {config.config_file}\n\n"
            f"{utils.to_json(config.app)}"
        )

    # if only one key is provided, return it
    if isinstance(api_keys, str):
        return api_keys

    global _api_key_counter
    with _api_key_lock:
        _api_key_counter += 1
        return api_keys[_api_key_counter % len(api_keys)]


def search_videos_pexels(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> List[MaterialInfo]:
    aspect = VideoAspect(video_aspect)
    video_orientation = aspect.name
    video_width, video_height = aspect.to_resolution()
    api_key = get_api_key("pexels_api_keys")
    headers = {
        "Authorization": api_key,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36",
    }
    # Build URL
    params = {"query": search_term, "per_page": 20, "orientation": video_orientation}
    query_url = f"https://api.pexels.com/videos/search?{urlencode(params)}"
    logger.info(f"searching videos: {query_url}, with proxies: {config.proxy}")

    try:
        r = requests.get(
            query_url,
            headers=headers,
            proxies=config.proxy,
            verify=_get_tls_verify(),
            timeout=(30, 60),
        )
        response = r.json()
        video_items = []
        if "videos" not in response:
            logger.error(f"search videos failed: {response}")
            return video_items
        videos = response["videos"]
        # loop through each video in the result
        for v in videos:
            duration = v["duration"]
            # check if video has desired minimum duration
            if duration < minimum_duration:
                continue
            video_files = v["video_files"]
            # loop through each url to determine the best quality
            for video in video_files:
                w = int(video["width"])
                h = int(video["height"])
                if w == video_width and h == video_height:
                    item = MaterialInfo()
                    item.provider = "pexels"
                    item.url = video["link"]
                    item.duration = duration
                    video_items.append(item)
                    break
        return video_items
    except Exception as e:
        logger.error(f"search videos failed: {str(e)}")

    return []


def search_videos_pixabay(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> List[MaterialInfo]:
    aspect = VideoAspect(video_aspect)

    video_width, video_height = aspect.to_resolution()

    api_key = get_api_key("pixabay_api_keys")
    # Build URL
    params = {
        "q": search_term,
        "video_type": "all",  # Accepted values: "all", "film", "animation"
        "per_page": 50,
        "key": api_key,
    }
    query_url = f"https://pixabay.com/api/videos/?{urlencode(params)}"
    logger.info(f"searching videos: {query_url}, with proxies: {config.proxy}")

    try:
        r = requests.get(
            query_url, proxies=config.proxy, verify=_get_tls_verify(), timeout=(30, 60)
        )
        response = r.json()
        video_items = []
        if "hits" not in response:
            logger.error(f"search videos failed: {response}")
            return video_items
        videos = response["hits"]
        # loop through each video in the result
        for v in videos:
            duration = v["duration"]
            # check if video has desired minimum duration
            if duration < minimum_duration:
                continue
            video_files = v["videos"]
            # loop through each url to determine the best quality
            for video_type in video_files:
                video = video_files[video_type]
                w = int(video["width"])
                # h = int(video["height"])
                if w >= video_width:
                    item = MaterialInfo()
                    item.provider = "pixabay"
                    item.url = video["url"]
                    item.duration = duration
                    video_items.append(item)
                    break
        return video_items
    except Exception as e:
        logger.error(f"search videos failed: {str(e)}")

    return []


def save_video(video_url: str, save_dir: str = "") -> str:
    if not save_dir:
        save_dir = utils.storage_dir("cache_videos")

    if not os.path.exists(save_dir):
        os.makedirs(save_dir)

    url_without_query = video_url.split("?")[0]
    url_hash = utils.md5(url_without_query)
    video_id = f"vid-{url_hash}"
    video_path = f"{save_dir}/{video_id}.mp4"

    # if video already exists, return the path
    if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
        logger.info(f"video already exists: {video_path}")
        return video_path

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36"
    }

    # if video does not exist, download it
    with open(video_path, "wb") as f:
        f.write(
            requests.get(
                video_url,
                headers=headers,
                proxies=config.proxy,
                verify=_get_tls_verify(),
                timeout=(60, 240),
            ).content
        )

    if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
        clip = None
        try:
            clip = VideoFileClip(video_path)
            duration = clip.duration
            fps = clip.fps
            if duration > 0 and fps > 0:
                return video_path
        except Exception as e:
            logger.warning(f"invalid video file: {video_path} => {str(e)}")
            try:
                os.remove(video_path)
            except Exception as remove_error:
                logger.warning(
                    f"failed to remove invalid video file: {video_path}, error: {str(remove_error)}"
                )
        finally:
            if clip is not None:
                try:
                    clip.close()
                except Exception as close_error:
                    logger.warning(
                        f"failed to close video clip: {video_path}, error: {str(close_error)}"
                    )
    return ""


def _resolve_material_dir(task_id: str) -> str:
    """解析素材保存目录：'task' 表示按任务隔离，无效路径回退到默认缓存目录。"""
    material_directory = config.app.get("material_directory", "").strip()
    if material_directory == "task":
        material_directory = utils.task_dir(task_id)
    elif material_directory and not os.path.isdir(material_directory):
        material_directory = ""
    return material_directory


def _fal_aspect_ratio(video_aspect: VideoAspect = VideoAspect.portrait) -> str:
    aspect = VideoAspect(video_aspect)
    video_width, video_height = aspect.to_resolution()
    if video_width > video_height:
        return "16:9"
    if video_height > video_width:
        return "9:16"
    return "1:1"


def _extract_fal_video_url(result) -> str:
    """从 fal.ai 返回结果中稳健地取出视频 URL（不同模型返回结构略有差异）。"""
    if not isinstance(result, dict):
        return ""
    video = result.get("video")
    if isinstance(video, dict) and video.get("url"):
        return video["url"]
    videos = result.get("videos")
    if isinstance(videos, list) and videos:
        first = videos[0]
        if isinstance(first, dict) and first.get("url"):
            return first["url"]
    if result.get("url"):
        return result["url"]
    return ""


def generate_videos_fal(
    task_id: str,
    search_terms: List[str],
    video_aspect: VideoAspect = VideoAspect.portrait,
    audio_duration: float = 0.0,
    max_clip_duration: int = 5,
    save_dir: str = "",
) -> List[str]:
    """
    用 fal.ai 的文生视频模型按场景生成 AI 片段，下载后复用现有 save_video 流程。

    这是付费 API（免费额度用完后按次计费），与 CapCut/Dreamina 订阅 token 无关。
    通过 fal_max_clips 限制单次任务生成数量，避免失控开销。
    """
    # 先校验配置再导入依赖：缺 key 时直接抛 ValueError，避免被缺失的可选依赖掩盖。
    api_key = get_api_key("fal_api_key")
    os.environ["FAL_KEY"] = api_key

    import fal_client  # 延迟导入：仅在 video_source == "fal" 时才需要该依赖

    model = config.app.get("fal_video_model", "fal-ai/wan/v2.6/text-to-video")
    try:
        max_clips = int(config.app.get("fal_max_clips", 8) or 8)
    except (TypeError, ValueError):
        max_clips = 8

    prompts = [str(t).strip() for t in (search_terms or []) if t and str(t).strip()]
    if not prompts:
        logger.error("no search terms available to build fal.ai prompts")
        return []

    clips_needed = max(1, math.ceil(audio_duration / max(1, max_clip_duration)))
    clips_needed = min(clips_needed, max_clips)

    aspect_ratio = _fal_aspect_ratio(video_aspect)
    logger.info(
        f"generating {clips_needed} AI clip(s) via fal.ai (model={model}, "
        f"aspect={aspect_ratio}, ~{max_clip_duration}s each). "
        f"PAID API after free credit — {clips_needed} billable generation(s) estimated."
    )

    if not save_dir:
        save_dir = _resolve_material_dir(task_id)

    video_paths: List[str] = []
    for i in range(clips_needed):
        prompt = prompts[i % len(prompts)]
        arguments = {
            "prompt": prompt,
            "aspect_ratio": aspect_ratio,
            "duration": str(max_clip_duration),
            "resolution": "1080p",
        }
        try:
            logger.info(f"[fal {i + 1}/{clips_needed}] generating: {prompt!r}")
            result = fal_client.subscribe(model, arguments=arguments, with_logs=False)
            video_url = _extract_fal_video_url(result)
            if not video_url:
                logger.error(f"fal.ai returned no video url: {result}")
                continue
            saved_video_path = save_video(video_url=video_url, save_dir=save_dir)
            if saved_video_path:
                logger.success(f"[fal {i + 1}/{clips_needed}] saved: {saved_video_path}")
                video_paths.append(saved_video_path)
        except Exception as e:
            msg = str(e)
            logger.error(f"fal.ai generation failed for prompt {prompt!r}: {msg}")
            # 账号级永久错误（余额耗尽 / 被锁 / 鉴权失败）对后续片段同样失败，
            # 立即终止，避免无谓地重复请求。
            lowered = msg.lower()
            if any(
                token in lowered
                for token in (
                    "exhausted balance",
                    "user is locked",
                    "top up your balance",
                    "unauthorized",
                    "invalid api key",
                    "forbidden",
                )
            ):
                logger.error(
                    "fal.ai account-level error detected; aborting remaining clips. "
                    "Check your key / balance at fal.ai/dashboard/billing."
                )
                break

    logger.success(f"generated {len(video_paths)} AI clip(s) via fal.ai")
    return video_paths


def download_videos(
    task_id: str,
    search_terms: List[str],
    source: str = "pexels",
    video_aspect: VideoAspect = VideoAspect.portrait,
    video_contact_mode: VideoConcatMode = VideoConcatMode.random,
    audio_duration: float = 0.0,
    max_clip_duration: int = 5,
) -> List[str]:
    if source == "fal":
        return generate_videos_fal(
            task_id=task_id,
            search_terms=search_terms,
            video_aspect=video_aspect,
            audio_duration=audio_duration,
            max_clip_duration=max_clip_duration,
        )

    valid_video_items = []
    valid_video_urls = []
    found_duration = 0.0
    search_videos = search_videos_pexels
    if source == "pixabay":
        search_videos = search_videos_pixabay

    for search_term in search_terms:
        video_items = search_videos(
            search_term=search_term,
            minimum_duration=max_clip_duration,
            video_aspect=video_aspect,
        )
        logger.info(f"found {len(video_items)} videos for '{search_term}'")

        for item in video_items:
            if item.url not in valid_video_urls:
                valid_video_items.append(item)
                valid_video_urls.append(item.url)
                found_duration += item.duration

    logger.info(
        f"found total videos: {len(valid_video_items)}, required duration: {audio_duration} seconds, found duration: {found_duration} seconds"
    )
    video_paths = []

    material_directory = _resolve_material_dir(task_id)

    concat_mode_value = getattr(video_contact_mode, "value", video_contact_mode)
    if concat_mode_value == VideoConcatMode.random.value:
        random.shuffle(valid_video_items)

    total_duration = 0.0
    for item in valid_video_items:
        try:
            logger.info(f"downloading video: {item.url}")
            saved_video_path = save_video(
                video_url=item.url, save_dir=material_directory
            )
            if saved_video_path:
                logger.info(f"video saved: {saved_video_path}")
                video_paths.append(saved_video_path)
                seconds = min(max_clip_duration, item.duration)
                total_duration += seconds
                if total_duration > audio_duration:
                    logger.info(
                        f"total duration of downloaded videos: {total_duration} seconds, skip downloading more"
                    )
                    break
        except Exception as e:
            logger.error(f"failed to download video: {utils.to_json(item)} => {str(e)}")
    logger.success(f"downloaded {len(video_paths)} videos")
    return video_paths


if __name__ == "__main__":
    download_videos(
        "test123", ["Money Exchange Medium"], audio_duration=100, source="pixabay"
    )
