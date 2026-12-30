#!/usr/bin/env python3

import time

from crowdin_common import parse_args, run_crowdin


if __name__ == '__main__':
   args = parse_args()
   run_crowdin(args, 'upload', 'sources')
   run_crowdin(args, 'upload', 'translations')
   # Give Crowdin time to process the uploads before downloading.
   time.sleep(10)
   run_crowdin(args, 'download')
