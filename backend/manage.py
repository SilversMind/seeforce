#!/usr/bin/env python
import os
import sys

if __name__ == "__main__":
    default = "c4_project.settings.test" if "test" in sys.argv else "c4_project.settings.dev"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default)
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
