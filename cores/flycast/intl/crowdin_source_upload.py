#!/usr/bin/env python3

from crowdin_common import parse_args, run_crowdin


if __name__ == '__main__':
   run_crowdin(parse_args(), 'upload', 'sources')
