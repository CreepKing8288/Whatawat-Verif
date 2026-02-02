import discord
import os
from threading import Thread
from http.server import HTTPServer, BaseHTTPRequestHandler

# --- Keep-alive Server ---
class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is alive!")

def run_health_check():
    # Render provides a PORT environment variable
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(('0.0.0.0', port), HealthCheckHandler)
    server.serve_forever()

# Start the health check in a separate thread
Thread(target=run_health_check, daemon=True).start()


# Bot token
hUIPJ21boH = os.getenv("DISCORD_TOKEN")

# Configurable IDs (set as env vars or replace with integers)
ANNOUNCE_CHANNEL_ID = int(os.environ.get("ANNOUNCE_CHANNEL_ID"))
VERIFIED_ROLE_ID = int(os.environ.get("VERIFIED_ROLE_ID"))
MOD_ROLE_ID = int(os.environ.get("MOD_ROLE_ID"))

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = discord.Client(intents=intents)
tree = discord.app_commands.CommandTree(bot)


@bot.event
async def on_ready():
    await tree.sync()
    print(f'Logged in as {bot.user.name} (ID: {bot.user.id})')
    print('------')


# Verification modal and approval UI
class VerificationModal(discord.ui.Modal, title="Server Verification"):
    reason = discord.ui.TextInput(label="Why do you want to be verified?", style=discord.TextStyle.long, required=True, max_length=1000)
    ReferBy = discord.ui.TextInput(label="WhoI Invited You?", style=discord.TextStyle.short, required=True, max_length=50)
    referral = discord.ui.TextInput(label="How did you hear about us?", style=discord.TextStyle.short, required=True, max_length=200)
    additional = discord.ui.TextInput(label="Anything else you'd like moderators to know?", style=discord.TextStyle.long, required=False, max_length=1000)

    def __init__(self):
        super().__init__()

    async def on_submit(self, interaction: discord.Interaction):
        submitter = interaction.user
        channel = bot.get_channel(ANNOUNCE_CHANNEL_ID) or interaction.channel

        embed = discord.Embed(title="New Verification Request", color=0x00FF00)
        embed.add_field(name="User", value=f"{submitter.mention} ({submitter.id})", inline=False)
        embed.add_field(name="Response", value=self.reason, inline=False)
        embed.add_field(name="ReferBy", value=self.ReferBy, inline=False)
        embed.add_field(name="Referral", value=self.referral if self.referral else "None", inline=False)
        embed.add_field(name="Additional Info", value=self.additional if self.additional else "None", inline=False)
        embed.set_thumbnail(url=submitter.display_avatar.url)

        view = ApprovalView(submitter.id)
        try:
            msg = await channel.send(embed=embed, view=view)
        except Exception:
            await interaction.response.send_message("Failed to submit your verification request. Please try again later.", ephemeral=True)
            return

        # Create a dedicated moderator thread for discussing this request.
        thread = None
        guild = interaction.guild or getattr(channel, "guild", None)
        thread_name = f"Verification - {submitter.display_name}"
        if guild is not None:
            # Try private thread first, fall back to public thread if private not available
            try:
                thread = await msg.create_thread(name=thread_name, type=discord.ChannelType.private_thread, auto_archive_duration=1440)
            except Exception:
                try:
                    thread = await msg.create_thread(name=thread_name, type=discord.ChannelType.public_thread, auto_archive_duration=1440)
                except Exception:
                    thread = None

            if thread is not None:
                # Try to add moderators to the thread (works for private threads)
                added = 0
                for member in guild.members:
                    if member.bot:
                        continue
                    if member.guild_permissions.manage_guild or member.guild_permissions.kick_members or member.guild_permissions.ban_members or (MOD_ROLE_ID != 0 and any(r.id == MOD_ROLE_ID for r in member.roles)):
                        try:
                            await thread.add_user(member)
                            added += 1
                        except Exception:
                            pass

                try:
                    await thread.send(f"Moderator thread for verification of {submitter.mention}. {added} moderators were added. Discuss here.")
                except Exception:
                    pass

        await interaction.response.send_message("Your verification has been submitted to the moderators.", ephemeral=True)


class ApprovalView(discord.ui.View):
    def __init__(self, target_user_id: int):
        super().__init__(timeout=None)
        self.target_user_id = target_user_id

    async def _is_moderator(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        if member.guild_permissions.manage_guild or member.guild_permissions.kick_members or member.guild_permissions.ban_members:
            return True
        if MOD_ROLE_ID != 0:
            return any(r.id == MOD_ROLE_ID for r in member.roles)
        return False

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.green)
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._is_moderator(interaction):
            await interaction.response.send_message("You do not have permission to approve.", ephemeral=True)
            return

        guild = interaction.guild
        target = guild.get_member(self.target_user_id)
        role = guild.get_role(VERIFIED_ROLE_ID) if VERIFIED_ROLE_ID != 0 else None

        if target and role:
            await target.add_roles(role, reason=f"Approved by {interaction.user}")
            await interaction.response.send_message(f"{target.mention} has been approved and given the verified role.")
        else:
            await interaction.response.send_message("Could not find target member or verified role is not configured.", ephemeral=True)

        for child in self.children:
            child.disabled = True
        await interaction.message.edit(view=self)

    @discord.ui.button(label="Reject", style=discord.ButtonStyle.red)
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._is_moderator(interaction):
            await interaction.response.send_message("You do not have permission to reject.", ephemeral=True)
            return

        guild = interaction.guild
        target = guild.get_member(self.target_user_id)
        if target:
            # Try to notify the target via DM. If DMs are closed, continue gracefully.
            dm_sent = True
            dm_message = (
                f"Hello {target.name},\n\n"
                f"Your verification request in **{guild.name}** has been rejected by {interaction.user}.\n\n"
                "If you believe this was a mistake, please contact the moderators."
            )
            try:
                await target.send(dm_message)
            except Exception:
                dm_sent = False

            if dm_sent:
                await interaction.response.send_message(f"{target.mention}'s verification request has been rejected. The member was notified via DM.")
            else:
                await interaction.response.send_message(f"{target.mention}'s verification request has been rejected. Could not send DM (they may have DMs disabled).", ephemeral=True)
        else:
            await interaction.response.send_message("Could not find target member.", ephemeral=True)

        for child in self.children:
            child.disabled = True
        await interaction.message.edit(view=self)


# Slash command to open verification modal
@tree.command(name="verify", description="Open the verification form")
async def verify(interaction: discord.Interaction):
    await interaction.response.send_modal(VerificationModal())


# Slash command for moderators to approve a member directly
@tree.command(name="approve", description="Approve a member and assign the verified role")
@discord.app_commands.describe(member="Member to approve")
async def approve(interaction: discord.Interaction, member: discord.Member):
    invoker = interaction.user
    if not (invoker.guild_permissions.manage_guild or invoker.guild_permissions.kick_members or invoker.guild_permissions.ban_members or (MOD_ROLE_ID != 0 and any(r.id == MOD_ROLE_ID for r in invoker.roles))):
        await interaction.response.send_message("You do not have permission to use this command.", ephemeral=True)
        return

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("This command must be used in a server.", ephemeral=True)
        return

    role = guild.get_role(VERIFIED_ROLE_ID) if VERIFIED_ROLE_ID != 0 else None
    if not role:
        await interaction.response.send_message("Verified role is not configured.", ephemeral=True)
        return

    try:
        await member.add_roles(role, reason=f"Approved by {invoker}")
        await interaction.response.send_message(f"{member.mention} has been approved and given the verified role.")
    except Exception as e:
        await interaction.response.send_message(f"Failed to assign role: {e}", ephemeral=True)


bot.run(hUIPJ21boH)