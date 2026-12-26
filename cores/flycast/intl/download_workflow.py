#!/usr/bin/env python3

import subprocess
import sys

from crowdin_common import parse_args, run_crowdin


if __name__ == '__main__':
   args = parse_args(with_path=True)
   subprocess.run([sys.executable, 'intl/crowdin_prep.py', args.dir_path, args.core_name], check=True)
   run_crowdin(args, 'download')
   subprocess.run([sys.executable, 'intl/crowdin_translate.py', args.dir_path, args.core_name], check=True)
