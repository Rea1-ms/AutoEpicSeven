import os
import re
import time
from datetime import datetime
from io import BytesIO

import cv2
import numpy as np
from PIL import Image

from module.logger.logger import logger
from module.logger.retention import error_context, prune_snapshots

_ERROR_ROOT = './log/error'


def save_error_log(config, device):
    """
    Save last 60 screenshots in ./log/error/<timestamp>
    Save logs to ./log/error/<timestamp>/log.txt

    Args:
        config: AzurLaneConfig object
        device: Device object
    """
    from module.base.utils import save_image
    from module.handler.sensitive_info import (
        handle_sensitive_image,
        handle_sensitive_logs,
    )
    if config.Error_SaveError:
        folder = f'{_ERROR_ROOT}/{int(time.time() * 1000)}'
        logger.warning(f'Saving error: {folder}')
        withheld = 0
        for target, frames in ((folder, device.screenshot_deque), (f'{folder}/tracking', device.screenshot_tracking)):
            if target == folder or frames:
                os.makedirs(target, exist_ok=True)
            for data in frames:
                # A single corrupt tracking PNG, failed detector or write must
                # not discard the rest of either queue or the text diagnostic.
                try:
                    image = data['image']
                    if isinstance(image, BytesIO):
                        with Image.open(BytesIO(image.getvalue())) as tracked:
                            image = np.asarray(tracked)
                    safe = handle_sensitive_image(image)
                    if safe is None:
                        withheld += 1
                        continue
                    image_time = datetime.strftime(data['time'], '%Y-%m-%d_%H-%M-%S-%f')
                    save_image(safe, f'{target}/{image_time}.png')
                except (cv2.error, OSError, RuntimeError, ValueError) as exc:
                    logger.warning(f'Skipping error screenshot: {type(exc).__name__}')
        if withheld:
            logger.warning(f'Withheld {withheld} unrecognized error screenshots')
        try:
            lines = error_context(logger.log_file)
        except (OSError, EOFError) as exc:
            logger.warning(f'Error log unavailable: {type(exc).__name__}')
            lines = []
        start = 0
        for index, line in enumerate(lines):
            if re.fullmatch('═{15,}', line.strip()):
                start = max(0, index - 2)
        with open(f'{folder}/log.txt', 'w', encoding='utf-8') as f:
            f.writelines(handle_sensitive_logs(lines[start:]))
        prune_snapshots(_ERROR_ROOT)
