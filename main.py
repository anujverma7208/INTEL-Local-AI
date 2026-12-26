
from core.agent import Intel
from config import AI_NAME, AI_VERSION, AI_FULL_NAME


def boot():

    print("=" * 65)

    print(r"""
     ___ _   _ _____ _____ _
    |_ _| \ | |_   _| ____| |
     | ||  \| | | | |  _| | |
     | || |\  | | | | |___| |___
    |___|_| \_| |_| |_____|_____|

    """)

    print(AI_FULL_NAME.upper())
    print(f"VERSION: {AI_VERSION}")
    print("LOCAL ARTIFICIAL INTELLIGENCE SYSTEM")

    print("=" * 65)


def main():

    boot()

    try:

        intel = Intel()

    except Exception as error:

        print(f"[BOOT ERROR] {error}")
        return

    print(f"\n[{AI_NAME}] All systems operational.")
    print(f"[{AI_NAME}] Awaiting your instructions.")
    print(f"[{AI_NAME}] Type 'help' to view available commands.\n")

    try:

        while True:

            command = input("YOU > ").strip()

            if command.lower() in (
                "exit",
                "quit",
                "shutdown"
            ):

                print(f"\n{AI_NAME} > Shutting down.")
                break

            try:

                response = intel.process(command)

                print(f"\n{AI_NAME} > {response}\n")

            except Exception as error:

                print(f"\n[PROCESSING ERROR] {error}\n")

    except (KeyboardInterrupt, EOFError):

        print(f"\n[{AI_NAME}] Shutdown requested.")

    finally:

        intel.shutdown()

        print(f"[{AI_NAME}] Shutdown complete.")


if __name__ == "__main__":

    main()
