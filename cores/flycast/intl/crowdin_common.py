"""Shared CLI setup for Flycast's translation scripts."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

import core_option_translation as t


INTL = Path(__file__).resolve().parent


def parse_args(with_path=False):
   parser = argparse.ArgumentParser(description='Set CROWDIN_API_KEY to your Crowdin token.')
   # Keep the old positional argument for callers outside the bundled workflows.
   parser.add_argument('api_key', nargs='?', default=os.environ.get('CROWDIN_API_KEY'),
                       help='legacy token argument, prefer CROWDIN_API_KEY')
   parser.add_argument('core_name', type=t.clean_file_name)
   if with_path:
      parser.add_argument('dir_path')
   args = parser.parse_args()
   if not args.api_key:
      parser.error('Set CROWDIN_API_KEY before running this script')
   if not args.core_name or args.core_name in ('.', '..'):
      parser.error('Expected a core name')
   return args


def run_crowdin(args, *command):
   jar = t.get_crowdin_client(str(INTL))
   template = (INTL / 'crowdin.yaml').read_text(encoding='utf-8')
   # Crowdin resolves the /intl/... paths relative to the config directory.
   # Use a private file at the core root and leave the template untouched.
   config = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=INTL.parent,
                                        suffix='.yaml', delete=False)
   try:
      with config:
         config.write(template.replace('_core_name_', args.core_name))
      subprocess.run(['java', '-jar', jar, *command, '--config', config.name],
                     env=dict(os.environ, CROWDIN_API_KEY=args.api_key), check=True)
   finally:
      os.unlink(config.name)
