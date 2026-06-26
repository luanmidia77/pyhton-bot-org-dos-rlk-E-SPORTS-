import discord
from discord.ext import commands
from discord import app_commands
import asyncio
import os
import threading
from flask import Flask

from filas import register_commands, get_all_views, ORG_LOGO_URL as FILAS_LOGO, partidas_ativas

convites_cache: dict[str, discord.Invite] = {}

app_flask = Flask(__name__)

@app_flask.route("/")
def home():
    return "ORG DOS RLK E-SPORTS — Bot Online ✅"

def rodar_servidor():
    app_flask.run(host="0.0.0.0", port=5000)

threading.Thread(target=rodar_servidor, daemon=True).start()

GUILD_ID = int(os.environ["DISCORD_GUILD_ID"])
TOKEN = os.environ["DISCORD_TOKEN"]

ATENDIMENTO_CATEGORY_ID = 1513710094406127623
LOG_CHANNEL_NAME = "logs-tickets"
HISTORICO_CHANNEL_NAME = "historico-partidas"
WELCOME_CHANNEL_ID = 1513710093613400258
INVITE_CHANNEL_ID  = 1513710093613400259
WELCOME_IMAGE_URL = "https://cdn.discordapp.com/attachments/1501032267609276527/1519595465065369623/file_00000000f288720ea3666bdd5d039cf0.png"
PAINEL_IMAGE_URL = "https://cdn.discordapp.com/attachments/1519589132505055262/1519592758971600937/file_00000000bed471f5ab2150bd5d39d604.png"
COR_PRINCIPAL = 0xB30000

CATEGORIAS = {
    "suporte":   {"emoji": "🎧", "label": "Suporte",        "prefixo": "suporte"},
    "evento":    {"emoji": "💰", "label": "Receber Evento",  "prefixo": "evento"},
    "mediador":  {"emoji": "🛡️", "label": "Vagas Mediador",  "prefixo": "mediador"},
    "reembolso": {"emoji": "💵", "label": "Reembolso",       "prefixo": "reembolso"},
}

PREFIXOS_TICKET = tuple(f"{v['prefixo']}-" for v in CATEGORIAS.values())


class DropdownTicket(discord.ui.Select):
    def __init__(self):
        opcoes = [
            discord.SelectOption(emoji="🎧", label="Suporte",        value="suporte",   description="Tire dúvidas e fale com nossa equipe."),
            discord.SelectOption(emoji="💰", label="Receber Evento",  value="evento",    description="Solicitações relacionadas a eventos e premiações."),
            discord.SelectOption(emoji="🛡️", label="Vagas Mediador", value="mediador",  description="Candidate-se para fazer parte da equipe."),
            discord.SelectOption(emoji="💵", label="Reembolso",       value="reembolso", description="Solicitações financeiras e reembolsos."),
        ]
        super().__init__(
            placeholder="Selecione o ticket que deseja abrir",
            min_values=1,
            max_values=1,
            options=opcoes,
            custom_id="dropdown_ticket"
        )

    async def callback(self, interaction: discord.Interaction):
        await criar_ticket(interaction, self.values[0])


class PainelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(DropdownTicket())


class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🔒 Fechar Ticket",    style=discord.ButtonStyle.danger,  custom_id="btn_fechar")
    async def fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await fechar_ticket(interaction)

    @discord.ui.button(label="👤 Assumir Ticket",   style=discord.ButtonStyle.blurple, custom_id="btn_assumir")
    async def assumir(self, interaction: discord.Interaction, button: discord.ui.Button):
        await assumir_ticket(interaction)

    @discord.ui.button(label="➕ Adicionar Usuário", style=discord.ButtonStyle.green,   custom_id="btn_adicionar")
    async def adicionar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalAdicionar())

    @discord.ui.button(label="➖ Remover Usuário",  style=discord.ButtonStyle.grey,    custom_id="btn_remover")
    async def remover(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalRemover())


class ModalAdicionar(discord.ui.Modal, title="➕ Adicionar Usuário ao Ticket"):
    id_usuario = discord.ui.TextInput(
        label="ID do Usuário",
        placeholder="Cole aqui o ID do usuário (ex: 123456789012345678)",
        required=True,
        max_length=20
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            membro = await interaction.guild.fetch_member(int(self.id_usuario.value))
        except Exception:
            await interaction.response.send_message("❌ Usuário não encontrado. Verifique o ID.", ephemeral=True)
            return
        await interaction.channel.set_permissions(membro, view_channel=True, send_messages=True, read_message_history=True)
        await interaction.response.send_message(f"✅ {membro.mention} foi adicionado ao ticket.")


class ModalRemover(discord.ui.Modal, title="➖ Remover Usuário do Ticket"):
    id_usuario = discord.ui.TextInput(
        label="ID do Usuário",
        placeholder="Cole aqui o ID do usuário (ex: 123456789012345678)",
        required=True,
        max_length=20
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            membro = await interaction.guild.fetch_member(int(self.id_usuario.value))
        except Exception:
            await interaction.response.send_message("❌ Usuário não encontrado. Verifique o ID.", ephemeral=True)
            return
        await interaction.channel.set_permissions(membro, overwrite=None)
        await interaction.response.send_message(f"✅ {membro.mention} foi removido do ticket.")


async def criar_ticket(interaction: discord.Interaction, categoria: str):
    guild = interaction.guild
    user = interaction.user
    info = CATEGORIAS[categoria]

    nome_canal = f"{info['prefixo']}-{user.name}".lower().replace(" ", "-")
    existing = discord.utils.get(guild.text_channels, name=nome_canal)
    if existing:
        await interaction.response.send_message(
            f"❌ Você já tem um ticket aberto: {existing.mention}", ephemeral=True
        )
        return

    category_obj = guild.get_channel(ATENDIMENTO_CATEGORY_ID)

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
    }
    for role in guild.roles:
        if role.permissions.administrator:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True, read_message_history=True
            )

    canal = await guild.create_text_channel(
        name=nome_canal,
        category=category_obj,
        overwrites=overwrites,
        topic=f"Ticket de {user.display_name} | Categoria: {info['label']}"
    )

    embed = discord.Embed(
        title="🎫 Bem-vindo ao seu atendimento da ORG DOS RLK.",
        description=(
            f"Olá, {user.mention}! 👋\n\n"
            f"📌 **Categoria:** {info['emoji']} {info['label']}\n\n"
            "Nossa equipe foi notificada e responderá em breve.\n\n"
            "Utilize os botões abaixo caso necessário:"
        ),
        color=COR_PRINCIPAL
    )
    embed.set_footer(text="ORG DOS RLK E-SPORTS")
    embed.set_thumbnail(url=guild.icon.url if guild.icon else None)
    embed.timestamp = discord.utils.utcnow()

    await canal.send(embed=embed, view=TicketView())
    await interaction.response.send_message(
        f"✅ Seu ticket foi aberto: {canal.mention}", ephemeral=True
    )


async def fechar_ticket(interaction: discord.Interaction):
    canal = interaction.channel
    guild = interaction.guild

    if not canal.name.startswith(PREFIXOS_TICKET):
        await interaction.response.send_message(
            "❌ Este comando só pode ser usado em um canal de ticket.", ephemeral=True
        )
        return

    embed = discord.Embed(
        title="🔒 Ticket Encerrado",
        description=f"Ticket fechado por {interaction.user.mention}.\n\nO canal será excluído em **5 segundos**.",
        color=discord.Color.red()
    )
    embed.set_footer(text="ORG DOS RLK E-SPORTS")
    await interaction.response.send_message(embed=embed)

    log_channel = discord.utils.get(guild.text_channels, name=LOG_CHANNEL_NAME)
    if log_channel:
        log_embed = discord.Embed(
            title="📋 Log de Ticket Fechado",
            description=(
                f"**Canal:** {canal.name}\n"
                f"**Fechado por:** {interaction.user.mention}"
            ),
            color=discord.Color.orange()
        )
        log_embed.set_footer(text="ORG DOS RLK E-SPORTS")
        log_embed.timestamp = discord.utils.utcnow()
        await log_channel.send(embed=log_embed)

    await asyncio.sleep(5)
    await canal.delete(reason=f"Ticket fechado por {interaction.user}")


async def assumir_ticket(interaction: discord.Interaction):
    if not interaction.channel.name.startswith(PREFIXOS_TICKET):
        await interaction.response.send_message(
            "❌ Este comando só pode ser usado em um canal de ticket.", ephemeral=True
        )
        return

    embed = discord.Embed(
        title="👤 Ticket Assumido",
        description=f"{interaction.user.mention} assumiu o atendimento deste ticket.",
        color=discord.Color.green()
    )
    embed.set_footer(text="ORG DOS RLK E-SPORTS")
    await interaction.response.send_message(embed=embed)


intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree

register_commands(tree, GUILD_ID)


@bot.event
async def on_ready():
    guild = discord.Object(id=GUILD_ID)
    tree.copy_global_to(guild=guild)
    try:
        await tree.sync(guild=guild)
        print("✅ Slash commands sincronizados com sucesso!")
    except discord.errors.Forbidden:
        print("⚠️  Sem permissão para sincronizar slash commands.")
    except Exception as e:
        print(f"⚠️  Erro ao sincronizar comandos: {e}")

    bot.add_view(PainelView())
    bot.add_view(TicketView())
    for view in get_all_views():
        bot.add_view(view)

    try:
        guild_obj = bot.get_guild(GUILD_ID)
        if guild_obj:
            for invite in await guild_obj.invites():
                convites_cache[invite.code] = invite
            print(f"✅ {len(convites_cache)} convites carregados no cache.")
    except Exception as e:
        print(f"⚠️  Não foi possível carregar convites: {e}")

    print(f"✅ Bot online como {bot.user} | Servidor ID: {GUILD_ID}")


@bot.event
async def on_invite_create(invite: discord.Invite):
    convites_cache[invite.code] = invite


@bot.event
async def on_invite_delete(invite: discord.Invite):
    convites_cache.pop(invite.code, None)


@bot.event
async def on_member_join(member: discord.Member):
    canal_entrada = member.guild.get_channel(WELCOME_CHANNEL_ID)
    if canal_entrada and isinstance(canal_entrada, discord.TextChannel):
        embed_bv = discord.Embed(
            color=0x8B0000,
            title="🏆🔥 BEM-VINDO(A) À ORG DOS RLK E-SPORTS! 🔥🏆",
            description=(
                f"Salve, {member.mention}! 👋\n\n"
                "Estamos felizes em ter você na nossa família. 💎\n\n"
                "🎮 Free Fire\n"
                "🏆 Campeonatos\n"
                "🤝 Novas amizades\n"
                "🚀 Crescimento dentro da organização\n\n"
                "💎 Boa sorte e seja bem-vindo(a)!"
            )
        )
        embed_bv.set_image(url=WELCOME_IMAGE_URL)
        embed_bv.set_footer(text="ORG DOS RLK E-SPORTS")
        await canal_entrada.send(
            content=f"🎉 {member.mention}, seja bem-vindo(a)!",
            embed=embed_bv
        )

    canal_invite = member.guild.get_channel(INVITE_CHANNEL_ID)
    if not canal_invite or not isinstance(canal_invite, discord.TextChannel):
        return

    inviter = None
    invite_count = 0
    try:
        novos_convites = {i.code: i for i in await member.guild.invites()}
        for codigo, convite_antigo in convites_cache.items():
            novo = novos_convites.get(codigo)
            if novo and novo.uses > convite_antigo.uses:
                inviter = convite_antigo.inviter
                invite_count = novo.uses
                break
        convites_cache.update(novos_convites)
    except Exception:
        pass

    if not inviter:
        return

    embed_inv = discord.Embed(
        description=(
            f"🏆 **{member.mention} entrou na melhor organização do cenário!**\n\n"
            f"🎯 **Quem convidou:** {inviter.mention}\n"
            f"📨 **Total de invites:** {invite_count}"
        ),
        color=0xFF0000
    )
    embed_inv.set_thumbnail(url=FILAS_LOGO)
    embed_inv.set_footer(text="ORG DOS RLK E-SPORTS • Suporte 24h")
    await canal_invite.send(embed=embed_inv)


@tree.command(name="painel", description="Envia o painel de atendimento no canal atual", guild=discord.Object(id=GUILD_ID))
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🎫 Central de Atendimento ORG DOS RLK",
        description=(
            "Bem-vindo à Central de Atendimento da **ORG DOS RLK