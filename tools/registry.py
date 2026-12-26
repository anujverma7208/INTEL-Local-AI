
from tools.system import SystemTools


class ToolRegistry:

    def __init__(self, system=None):

        self.system = system if system is not None else SystemTools()

        self.tools = {}

        self.register_tools()

    def register(self, name, description, function, parameters):

        self.tools[name] = {
            "name": name,
            "description": description,
            "function": function,
            "parameters": parameters
        }

    def register_tools(self):

        self.register(
            name="open_application",
            description="Launch an installed Windows application",
            function=self.system.open_application,
            parameters={"name": "string"}
        )

        self.register(
            name="get_time",
            description="Get the current local time",
            function=self.system.get_time,
            parameters={}
        )

        self.register(
            name="get_date",
            description="Get the current local date",
            function=self.system.get_date,
            parameters={}
        )

        self.register(
            name="system_info",
            description="Get computer and operating system information",
            function=self.system.system_info,
            parameters={}
        )

        self.register(
            name="list_applications",
            description="List discovered Windows applications",
            function=self.system.list_applications,
            parameters={}
        )

        self.register(
            name="refresh_applications",
            description="Refresh the installed application list",
            function=self.system.refresh_applications,
            parameters={}
        )

    def get_tools(self):

        return [
            {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["parameters"]
            }
            for tool in self.tools.values()
        ]

    def execute(self, name, arguments=None):

        if arguments is None:
            arguments = {}

        if not isinstance(name, str) or name not in self.tools:

            return f"Unknown tool: {name}"

        if not isinstance(arguments, dict):

            return "Invalid tool arguments."

        tool = self.tools[name]

        expected = tool["parameters"]

        if set(arguments) != set(expected):

            return "Incorrect tool parameters."

        for key, value in arguments.items():

            if expected[key] == "string":

                if not isinstance(value, str) or not value.strip():

                    return f"Invalid value for {key}."

        try:

            return tool["function"](**arguments)

        except Exception as error:

            return f"Tool execution failed: {error}"
