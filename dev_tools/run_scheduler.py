"""Run a named game scheduler in the foreground from the project root."""
import argparse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', help='Existing game configuration name, e.g. aes')
    args = parser.parse_args()

    from aes import AutoEpicSeven
    AutoEpicSeven(args.profile).loop()


if __name__ == '__main__':
    main()
