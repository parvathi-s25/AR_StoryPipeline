"""
logger.py

Central logger for the AR Storytelling Pipeline.
"""

import logging


def setup_logger():

    logger = logging.getLogger("ARPipeline")

    if logger.hasHandlers():
        return logger

    logger.setLevel(logging.INFO)

    formatter = logging.Formatter(
        "[%(levelname)s] %(message)s"
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    logger.addHandler(console_handler)

    return logger