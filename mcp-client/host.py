import asyncio
from contextlib import AsyncExitStack
from typing import Any

import httpx

from openai import OpenAI
from client import MCPClient
from dotenv import load_dotenv
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

load_dotenv()

system_prompt = """
For Israeli weather forecast, always call tools in this exact order:
1. open_weather_forecast_israel
2. enter_weather_forecast_city_israel
3. select_weather_forecast_city_israel
4. get_weather_forecast_page_content_israel
Do not call them in another order.
"""

class ChatHost:
    def __init__(self):
        self.mcp_clients: list[MCPClient] = [
            MCPClient("../mcp-server/weather_israel.py"),
            MCPClient("../mcp-server/weather.py")
        ]
        self.tool_clients: dict[str, tuple[MCPClient, str]] = {}
        self.clients_connected = False
        self.exit_stack = AsyncExitStack()
        # self.anthropic = Anthropic()
        # For Netfree
        transport = httpx.HTTPTransport(verify=False)
        self.openai = OpenAI(http_client=httpx.Client(transport=transport))

    async def connect_mcp_clients(self):
        """Connect all configured MCP clients once."""
        if self.clients_connected:
            return

        for client in self.mcp_clients:
            if client.session is None:
                await client.connect_to_server()

        if not self.mcp_clients:
            raise RuntimeError("No MCP clients are connected")

        self.clients_connected = True

    async def get_available_tools(self) -> list[dict[str, Any]]:
        """Collect tools from all MCP clients and map them back to their owner."""
        await self.connect_mcp_clients()
        self.tool_clients = {}
        available_tools: list[dict[str, Any]] = []

        for client in self.mcp_clients:
            if client.session is None:
                print(f"Warning: MCP client {client.client_name} is not connected, skipping")
                continue

            try:
                response = await client.session.list_tools()
                for tool in response.tools:
                    exposed_name = f"{client.client_name}__{tool.name}"
                    if exposed_name in self.tool_clients:
                        raise RuntimeError(f"Duplicate tool name detected: {exposed_name}")

                    self.tool_clients[exposed_name] = (client, tool.name)
                    available_tools.append(
                        {
                            "name": exposed_name,
                            "description": f"[{client.client_name}] {tool.description}",
                            "input_schema": tool.inputSchema,
                        }
                    )
            except Exception as e:
                print(f"Warning: Failed to get tools from {client.client_name}: {str(e)}")
                continue

        if not available_tools:
            raise RuntimeError("No tools available from any MCP client")

        return available_tools


    async def process_query(self, query: str) -> str:
        """Process a query using OpenAI and available MCP tools"""
        messages = [{"role": "system", "content": system_prompt},{"role": "user", "content": query}]
        mcp_tools = await self.get_available_tools()
        final_text = []

        openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool["description"],
                    "parameters": tool["input_schema"],
                },
                
            }
            for tool in mcp_tools
        ]

        while True:
            response = self.openai.chat.completions.create(
                model="gpt-4o-mini",
                messages=messages,
                tools=openai_tools,
                tool_choice="auto",
            )

            message = response.choices[0].message

            if message.content:
                final_text.append(message.content)

            if not message.tool_calls:
                break

            messages.append(message)

            for tool_call in message.tool_calls:
                tool_name = tool_call.function.name
                tool_args = tool_call.function.arguments

                import json
                tool_args = json.loads(tool_args) if tool_args else {}

                if tool_name not in self.tool_clients:
                    raise RuntimeError(f"Unknown tool requested by model: {tool_name}")

                client, original_tool_name = self.tool_clients[tool_name]

                result = await client.session.call_tool(original_tool_name, tool_args)

                final_text.append(f"[Calling tool {tool_name} with args {tool_args}]")

                tool_text = ""
                for item in result.content:
                    if hasattr(item, "text"):
                        tool_text += item.text

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": tool_text,
                    }
                )

        return "\n".join(final_text)
    async def chat_loop(self):
            """Run an interactive chat loop"""
            print("\nMCP Client Started!")
            print("Type your queries or 'quit' to exit.")
            
            while True:
                try:
                    query = input("\nQuery: ").strip()
                    
                    if query.lower() == 'quit':
                        break
                    
                    response = await self.process_query(query)
                    print("\n" + response)
                    
                except Exception as e:
                    print(f"\nchat_loop Error: {str(e)}")
                    
async def cleanup(self):
    for client in self.mcp_clients:
        try:
            await client.cleanup()
        except RuntimeError as e:
            print(f"client cleanup warning: {e}")
        except Exception as e:
            print(f"client cleanup error: {e}")
    
async def main():
    host = ChatHost()
    try:
        await host.chat_loop()
    finally:
        await host.cleanup()
        
if __name__ == "__main__":
    asyncio.run(main())
