
import os
import re
import json
import platform
import subprocess

from datetime import datetime
from difflib import get_close_matches


class SystemTools:

    def __init__(self):

        self.applications = {}

        self.refresh_applications()

    # ==================================
    # BASIC SYSTEM FUNCTIONS
    # ==================================

    @staticmethod
    def get_time():

        return datetime.now().strftime("%I:%M:%S %p")

    @staticmethod
    def get_date():

        return datetime.now().strftime("%d %B %Y")

    @staticmethod
    def system_info():

        return (
            f"OS: {platform.system()}\n"
            f"Version: {platform.release()}\n"
            f"Processor: {platform.processor()}\n"
            f"Architecture: {platform.machine()}"
        )

    # ==================================
    # NAME NORMALIZATION
    # ==================================

    @staticmethod
    def normalize(name):

        return re.sub(
            r"[^a-z0-9]+",
            " ",
            name.lower()
        ).strip()

    # ==================================
    # APPLICATION DISCOVERY ENGINE
    # ==================================

    def refresh_applications(self):

        if platform.system() != "Windows":
            return "Application discovery requires Windows."

        script = r"""
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8

        $apps = @()

        $folders = @(
            [Environment]::GetFolderPath("DesktopDirectory"),
            [Environment]::GetFolderPath("CommonDesktopDirectory"),
            [Environment]::GetFolderPath("Programs"),
            [Environment]::GetFolderPath("CommonPrograms")
        )

        foreach ($folder in $folders) {

            if ($folder -and (Test-Path $folder)) {

                Get-ChildItem -LiteralPath $folder `
                    -Filter "*.lnk" -File -Recurse `
                    -ErrorAction SilentlyContinue |
                    ForEach-Object {

                        $apps += [PSCustomObject]@{
                            Name = $_.BaseName
                            Target = $_.FullName
                            Type = "shortcut"
                        }
                    }
            }
        }

        Get-StartApps -ErrorAction SilentlyContinue |
            ForEach-Object {

                $apps += [PSCustomObject]@{
                    Name = $_.Name
                    Target = $_.AppID
                    Type = "app"
                }
            }

        ConvertTo-Json -InputObject @($apps) -Compress
        """

        try:

            result = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=True
            )

            records = json.loads(result.stdout)

            if isinstance(records, dict):
                records = [records]

            discovered = {}

            for app in records:

                name = self.normalize(app["Name"])

                if name and app["Target"]:

                    discovered.setdefault(name, app)

            self.applications = discovered

            message = (
                f"{len(self.applications)} "
                "applications discovered."
            )

            print(f"[INTEL:TOOLS] {message}")

            return message

        except Exception as error:

            return f"Application discovery failed: {error}"

    # ==================================
    # APPLICATION SEARCH ENGINE
    # ==================================

    def find_application(self, name):

        query = self.normalize(name)

        if not query:
            return []

        aliases = {
            "chrome": "google chrome",
            "vscode": "visual studio code",
            "vs code": "visual studio code",
            "edge": "microsoft edge",
            "word": "microsoft word",
            "excel": "microsoft excel",
            "ppt": "powerpoint"
        }

        query = aliases.get(query, query)

        # Exact match
        if query in self.applications:

            return [self.applications[query]]

        # Match complete words
        matches = []

        for app_name, app in self.applications.items():

            if f" {query} " in f" {app_name} ":

                matches.append(app)

        return matches

    # ==================================
    # APPLICATION EXECUTION ENGINE
    # ==================================

    def open_application(self, name):

        if platform.system() != "Windows":
            return "Application launching requires Windows."

        matches = self.find_application(name)

        if not matches:

            suggestions = get_close_matches(
                self.normalize(name),
                list(self.applications),
                n=5,
                cutoff=0.5
            )

            if suggestions:

                names = [
                    self.applications[key]["Name"]
                    for key in suggestions
                ]

                return (
                    f"Application '{name}' not found.\n"
                    "Did you mean: "
                    + ", ".join(names)
                    + "?"
                )

            return f"Application '{name}' not found."

        # Avoid launching the wrong application
        if len(matches) > 1:

            names = "\n".join(
                f"- {app['Name']}"
                for app in matches
            )

            return (
                "Multiple applications found:\n"
                + names
                + "\nPlease specify the exact name."
            )

        app = matches[0]

        try:

            if app["Type"] == "shortcut":

                os.startfile(app["Target"])

            else:

                subprocess.Popen([
                    "explorer.exe",
                    "shell:AppsFolder\\" + app["Target"]
                ])

            return (
                f"Launch requested for {app['Name']}."
            )

        except OSError as error:

            return f"Unable to launch {app['Name']}: {error}"

    # ==================================
    # DISPLAY INSTALLED APPLICATIONS
    # ==================================

    def list_applications(self):

        if not self.applications:

            return "No applications discovered."

        names = sorted(
            app["Name"]
            for app in self.applications.values()
        )

        return (
            f"Discovered applications: {len(names)}\n\n"
            + "\n".join(names)
        )
