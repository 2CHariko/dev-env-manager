import sys

sys.dont_write_bytecode = True
from dev_env_manager.cli import main

if __name__ == "__main__":
    sys.exit(main())
